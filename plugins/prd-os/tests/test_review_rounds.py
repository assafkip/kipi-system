"""PRD review rounds are counted, capped and scoped in code (ASK-6627, items a and b).

Every test runs the real findings_writer.py and prd_runner.py as subprocesses against an
ephemeral repo under tmp_path (conftest's fake_repo), so no live ledger or state is touched.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import review_rounds  # noqa: E402

PRD = "prd-x"
BODY_LINES = [f"line {i}" for i in range(1, 31)]


@pytest.fixture
def repo(fake_repo, write_config):
    write_config(fake_repo, {"config_schema_version": 1, "prds_dir": ".prd-os/prds",
                             "issues_dir": ".prd-os/issues", "findings_dir": ".prd-os/findings",
                             "state_dir": ".claude/state"})
    spec = fake_repo / ".prd-os/prds" / f"{PRD}.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("---\nid: prd-x\ntitle: t\nstatus: draft\n---\n\n" + "\n".join(BODY_LINES) + "\n")
    return fake_repo


def spec_of(repo):
    return repo / ".prd-os/prds" / f"{PRD}.md"


def edit_line(repo, old, new):
    p = spec_of(repo)
    p.write_text(p.read_text().replace(old, new))


def line_of(repo, text):
    return [i for i, l in enumerate(spec_of(repo).read_text().splitlines(), 1) if l == text][0]


def add(run, repo, items, source="codex-review"):
    return run(repo, "add", PRD, "--source", source, stdin_text=json.dumps(items))


def findings(repo):
    f = repo / ".prd-os/findings" / f"{PRD}-findings.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.is_file() else []


def ledger(repo):
    f = repo / ".prd-os/findings" / f"{PRD}-review-rounds.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()]


# ---- a: rounds counted and capped -----------------------------------------------------

def test_a_third_standard_round_is_refused_with_a_clear_message(repo, run_findings_writer):
    assert add(run_findings_writer, repo, [{"severity": "major", "body": "gap one", "cites": "3"}]).returncode == 0
    edit_line(repo, "line 20", "line 20 changed")
    at = str(line_of(repo, "line 20 changed"))
    r2 = add(run_findings_writer, repo, [{"severity": "major", "body": "gap two", "cites": at}])
    assert r2.returncode == 0, r2.stderr
    r3 = add(run_findings_writer, repo, [{"severity": "major", "body": "gap three", "cites": at}])
    assert r3.returncode == 2
    assert "review cap reached for standard" in r3.stderr and "2/2" in r3.stderr
    assert "sudo" in r3.stderr, "the refusal must print the one-time founder command"
    assert [f["body"] for f in findings(repo)] == ["gap one", "gap two"], "a refused round must record nothing"


def test_a_second_round_needs_a_recorded_blocker_or_major(repo, run_findings_writer):
    assert add(run_findings_writer, repo, [{"severity": "minor", "body": "a nit-ish gap", "cites": "3"}]).returncode == 0
    r2 = add(run_findings_writer, repo, [{"severity": "major", "body": "another", "cites": "3"}])
    assert r2.returncode == 2
    assert "blocker or major" in r2.stderr
    # Negative control: the same sequence with a major in round 1 is allowed (see the test
    # above), so this refusal is the rule and not a broken fixture.


def test_a_clean_record_review_is_a_round_and_a_clean_first_round_blocks_a_second(repo, run_findings_writer):
    ok = run_findings_writer(repo, "record-review", PRD, "--source", "codex-review")
    assert ok.returncode == 0, ok.stderr
    again = run_findings_writer(repo, "record-review", PRD, "--source", "codex-review")
    assert again.returncode == 2 and "blocker or major" in again.stderr


def test_adversarial_has_its_own_cap_of_one(repo, run_findings_writer):
    assert add(run_findings_writer, repo, [{"severity": "minor", "body": "x"}], "codex-adversarial").returncode == 0
    r = add(run_findings_writer, repo, [{"severity": "major", "body": "y"}], "codex-adversarial")
    assert r.returncode == 2 and "adversarial" in r.stderr


def test_prd_runner_review_round_claims_checks_and_refuses(repo, run_prd_runner, run_findings_writer):
    dry = run_prd_runner(repo, "review-round", PRD, "--dry")
    assert dry.returncode == 0 and json.loads(dry.stdout)["round"] == 1
    assert not (repo / ".prd-os/findings" / f"{PRD}-review-rounds.jsonl").exists(), "--dry claimed a round"
    claim = run_prd_runner(repo, "review-round", PRD)
    assert claim.returncode == 0 and json.loads(claim.stdout)["round"] == 1
    # The writer reuses the open claim; it does not count a second round.
    assert add(run_findings_writer, repo, [{"severity": "major", "body": "g", "cites": "3"}]).returncode == 0
    assert [e["event"] for e in ledger(repo)] == ["claim", "complete"]
    # Round 2 is claimable (a major was recorded), round 3 is refused before any reviewer runs.
    assert run_prd_runner(repo, "review-round", PRD).returncode == 0
    assert add(run_findings_writer, repo, [{"severity": "major", "body": "h", "cites": "3"}]).returncode == 0
    refused = run_prd_runner(repo, "review-round", PRD)
    assert refused.returncode == 2 and "review cap reached" in refused.stderr


def test_an_env_var_does_not_raise_the_cap(repo, run_findings_writer):
    env = {"ISSUE_ALLOW_REVIEW_REPEAT": "1", "PRD_ALLOW_REVIEW_REPEAT": "1", "KIPI_REVIEW_CAP_OVERRIDE": "1"}
    for n in range(2):
        edit_line(repo, f"line {20 + n}", f"line {20 + n} changed")
        assert run_findings_writer(repo, "add", PRD, "--source", "codex-review", env_extra=env,
                                   stdin_text=json.dumps([{"severity": "major", "body": f"g{n}",
                                                           "cites": str(20 + n)}])).returncode == 0
    r = run_findings_writer(repo, "add", PRD, "--source", "codex-review", env_extra=env,
                            stdin_text=json.dumps([{"severity": "major", "body": "g9", "cites": "3"}]))
    assert r.returncode == 2


def test_the_founder_record_grants_a_third_round_in_process(repo):
    class Cfg:  # the two paths review_rounds reads
        findings_dir = repo / ".prd-os/findings"
        prds_dir = repo / ".prd-os/prds"
    for _ in range(2):
        rnd = review_rounds.begin(Cfg, PRD, "standard", reader=lambda *_: 0)
        review_rounds.complete(Cfg, PRD, rnd, [{"severity": "major", "body": "g", "cites": ""}], [])
    with pytest.raises(review_rounds.RoundRefused):
        review_rounds.begin(Cfg, PRD, "standard", reader=lambda *_: 0)
    assert review_rounds.begin(Cfg, PRD, "standard", reader=lambda *_: 1).number == 3


# ---- b: later-round findings are filtered in code ---------------------------------------

def test_a_later_round_keeps_a_delta_line_and_drops_the_rest_and_logs_it(repo, run_findings_writer):
    assert add(run_findings_writer, repo, [{"severity": "major", "body": "first gap", "cites": "8"}]).returncode == 0
    edit_line(repo, "line 20", "line 20 changed")      # the delta is body line 20 (file line 26)
    delta_line = line_of(repo, "line 20 changed")
    r = add(run_findings_writer, repo, [
        {"severity": "major", "body": "the changed paragraph contradicts the goal", "cites": str(delta_line)},
        {"severity": "major", "body": "an unrelated old section is thin", "cites": "10"},
        {"severity": "major", "body": "a gap with no citation at all"},
        {"severity": "blocker", "body": "a blocker far from the delta is still kept", "cites": "10"},
    ])
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["dropped"] == 2 and out["round"] == 2
    bodies = [f["body"] for f in findings(repo) if f.get("review_round") == 2]
    assert bodies == ["the changed paragraph contradicts the goal", "a blocker far from the delta is still kept"]
    assert "dropped (round 2, cites no line of the delta)" in r.stderr
    complete = [e for e in ledger(repo) if e["event"] == "complete"][-1]
    assert len(complete["dropped"]) == 2, "a drop is logged in the ledger, not only on stderr"


def test_round_one_keeps_everything_including_uncited_findings(repo, run_findings_writer):
    r = add(run_findings_writer, repo, [{"severity": "major", "body": "no cite, round one"},
                                        {"severity": "minor", "body": "another", "cites": "9"}])
    assert r.returncode == 0 and json.loads(r.stdout)["dropped"] == 0
    assert len(findings(repo)) == 2


def test_a_bare_line_number_cites_this_prds_own_file(repo, run_findings_writer):
    add(run_findings_writer, repo, [{"severity": "major", "body": "g", "cites": "9"}])
    assert findings(repo)[0]["cites"] == f"{PRD}.md:9"


def test_a_closed_finding_reopened_in_a_later_round_is_dropped(repo, run_findings_writer):
    # Raise A and B in the first round and only A again in the second: B is closed. The
    # cap leaves no third round, so the closure rule is exercised through the ledger
    # directly with the founder's grant standing in for the record.
    class Cfg:
        findings_dir = repo / ".prd-os/findings"
        prds_dir = repo / ".prd-os/prds"
    grant = lambda *_: 1
    A = {"severity": "major", "body": "the guard skips a symlink and reports success", "cites": f"{PRD}.md:8"}
    B = {"severity": "major", "body": "archived passes no timeout so the sweep hangs", "cites": f"{PRD}.md:12"}
    r1 = review_rounds.begin(Cfg, PRD, "standard", reader=grant)
    review_rounds.complete(Cfg, PRD, r1, [A, B], [])
    edit_line(repo, "line 20", "line 20 changed")
    r2 = review_rounds.begin(Cfg, PRD, "standard", reader=grant)
    review_rounds.complete(Cfg, PRD, r2, [{**A, "body": "the guard still skips a symlink and reports success"}], [])
    edit_line(repo, "line 21", "line 21 changed")
    r3 = review_rounds.begin(Cfg, PRD, "standard", reader=lambda *_: 2)
    changed = [i for i, l in enumerate(spec_of(repo).read_text().splitlines(), 1) if l.endswith("changed")]
    reopen = {"severity": "major", "body": "archived passes no timeout so a hook hangs the sweep",
              "cites": f"{PRD}.md:{changed[-1]}"}
    fresh = {"severity": "major", "body": "a brand new defect in the edit", "cites": f"{PRD}.md:{changed[-1]}"}
    kept, dropped = review_rounds.apply_filter(r3, [reopen, fresh])
    assert [i["body"] for i in kept] == [fresh["body"]]
    assert [(i["body"], why) for i, why in dropped] == [(reopen["body"],
                                                         "reopens a finding an earlier round closed")]
