"""/issue-review rounds in code (ASK-6627, items b, c and d).

Founder 2026-12-15: "this can't be only enforced in prose. Must be code". Founder ruling
2026-11-14: "one review per issue through pr-review-agent.sh, a second round only for a
blocker or major, delta only."

Every fixture is a virgin tmp_path repo built by the same builder as test_size_class_depth
(an L change, so the standard cap is 2). A decision-run grant is read through
issue_runner._grant_reader; tests that need a grant point it at a fixture ledger with the
REAL reader, so the id, digest, used and self-grant checks run for real.
"""
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

import pytest

DSSE = Path(__file__).resolve().parent
sys.path.insert(0, str(DSSE))
_spec = importlib.util.spec_from_file_location("_size_fx", DSSE / "test_size_class_depth.py")
_sd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sd)
_issue, _state, _run = _sd._issue, _sd._state, _sd._fx._run if hasattr(_sd._fx, "_run") else None
import issue_runner  # noqa: E402
import review_cap_grants  # noqa: E402
import review_discipline  # noqa: E402

BIG = _sd.BIG_FILE
ISSUE = None


@pytest.fixture(autouse=True)
def _no_worker_classifier(monkeypatch):
    monkeypatch.delenv("KIPI_SIZE_CLASSIFIER", raising=False)


def l_repo(tmp_path):
    return _sd._sized_repo(tmp_path, {"scripts/big.py": BIG})


def add_findings(repo, source, items, **kw):
    import subprocess
    env = dict(os.environ)
    for leak in ("CLAUDE_PROJECT_DIR", "KIPI_HOME", "QROOT"):
        env.pop(leak, None)
    issue_id = _state(repo)["issue_id"]
    return subprocess.run([sys.executable, str(DSSE / "issue_findings.py"), "add", issue_id,
                           "--source", source], input=json.dumps(items), cwd=repo,
                          capture_output=True, text=True, env=env)


def findings(repo):
    issue_id = _state(repo)["issue_id"]
    f = next((repo / ".prd-os").glob(f"**/{issue_id}-findings.jsonl"), None)
    return [json.loads(x) for x in f.read_text().splitlines()] if f else []


def claim(repo, kind="standard", env=None):
    return _issue(repo, "record-review", kind, env_extra=env) if env else _issue(repo, "record-review", kind)


def finish(repo, kind="standard"):
    """Complete the claimed round. A claim nothing completed is retried, not recounted
    (PR #1202 round 3), so a test that wants a SPENT round must finish it."""
    art = repo / f"{kind}-evidence.md"
    art.write_text("reviewer ran\n")
    r = _issue(repo, "complete-review", kind, "--verdict", "REQUEST CHANGES (test)",
               "--evidence-file", str(art))
    assert r.returncode == 0, r.stderr
    return r


# ---- c: a second round only after a recorded blocker or major -------------------------

def test_a_second_standard_round_is_refused_when_round_one_recorded_only_a_minor(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo).returncode == 0
    assert add_findings(repo, "codex-review", [{"severity": "minor", "body": "a nit",
                                                "affected_path": "scripts/big.py:5"}]).returncode == 0
    finish(repo)
    r = claim(repo)
    assert r.returncode == 2
    assert "blocker or major" in r.stderr and "only minor" in r.stderr
    assert _state(repo)["review_rounds"]["standard"] == 1, "a refused claim must not burn a round"


def test_a_second_round_is_refused_when_round_one_recorded_nothing(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo).returncode == 0
    finish(repo)
    r = claim(repo)
    assert r.returncode == 2 and "recorded no findings" in r.stderr


def test_control_a_second_round_is_allowed_after_a_recorded_major(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo).returncode == 0
    assert add_findings(repo, "codex-review", [{"severity": "major", "body": "real defect",
                                                "affected_path": "scripts/big.py:5"}]).returncode == 0
    finish(repo)
    r = claim(repo)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["round"] == 2


def test_dry_run_reports_the_same_refusal(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo).returncode == 0
    finish(repo)
    out = json.loads(_issue(repo, "record-review", "standard", "--dry").stdout)
    assert out["would_claim"] is False


# ---- d: the cap override is not an env var ---------------------------------------------

def test_the_old_env_var_no_longer_raises_the_cap(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo, "adversarial").returncode == 0           # L: adversarial cap is 1
    finish(repo, "adversarial")
    r = claim(repo, "adversarial", env={"ISSUE_ALLOW_REVIEW_REPEAT": "1"})
    assert r.returncode == 2 and "review cap reached" in r.stderr
    assert "review-cap-decide.py" in r.stderr, "the refusal names the decision run"
    assert "sudo" not in r.stderr
    # And it does not tell the agent to set an env var.
    assert "ISSUE_ALLOW_REVIEW_REPEAT" not in r.stderr


def _fixture_grant(path, issue_id, digest, gid="grant-1", **over):
    rec = {"id": gid, "subject": issue_id, "review_kind": "adversarial", "digest": digest,
           "extra_rounds": 1, "requested_by": "session:asker", "requested_session": "asker",
           "decided_by": "decision-run:d1", "decided_session": "d1", "reason": "blocker finding-2 open",
           "evidence": {"open_findings": [{"id": "finding-2", "severity": "blocker"}], "delta": False}}
    rec.update(over)
    with open(path, "a") as fh:
        fh.write(json.dumps(rec) + "\n")

    # The decision run writes this row beside every grant (ASK-6627); the reader asks for it.
    import hashlib as _hl
    with open(os.path.join(os.path.dirname(str(path)), "review-cap-decisions.jsonl"), "a") as dfh:
        dfh.write(json.dumps({"outcome": "granted", "grant_id": rec["id"], "subject": rec["subject"],
                              "review_kind": rec["review_kind"], "digest": rec["digest"],
                              "reason": rec["reason"],
                              "reason_sha256": _hl.sha256(rec["reason"].encode()).hexdigest()}) + "\n")


@pytest.fixture
def grants(tmp_path, monkeypatch):
    """The real reader, pointed at a fixture ledger. Never the real ~/.config."""
    import functools
    ledger = str(tmp_path / "grants.jsonl")
    monkeypatch.setattr(issue_runner, "_grant_reader",
                        functools.partial(review_cap_grants.read_grant, path=ledger))
    return ledger


def _verdict(repo, issue_id, current=1, cap=1, used=()):
    paths = types.SimpleNamespace(findings_dir=repo / "no-findings", repo_root=repo)
    state = {"issue_id": issue_id, "review_log": [{"kind": "adversarial", "grant": g} for g in used]}
    return issue_runner._round_verdict(paths, state, "adversarial", current, cap)


def test_a_decision_grant_lifts_the_cap_for_exactly_one_round(tmp_path, grants):
    repo = l_repo(tmp_path)
    tree = issue_runner._worktree_tree(repo)
    _fixture_grant(grants, "ASK-9", tree)
    ok, _, gid = _verdict(repo, "ASK-9")
    assert ok and gid == "grant-1"
    # used: the claim that took it is in review_log, so it cannot lift the cap again
    ok2, why, _ = _verdict(repo, "ASK-9", current=2, used=("grant-1",))
    assert not ok2 and "already used" in why
    # another issue id gets nothing from it
    ok3, why3, _ = _verdict(repo, "ASK-OTHER")
    assert not ok3 and "no grant on file" in why3


def test_a_grant_for_another_tree_or_a_self_decided_one_is_refused(tmp_path, grants):
    repo = l_repo(tmp_path)
    _fixture_grant(grants, "ASK-9", "deadbeef" * 5)
    ok, why, _ = _verdict(repo, "ASK-9")
    assert not ok and "another content digest" in why
    _fixture_grant(grants, "ASK-8", issue_runner._worktree_tree(repo),
                   decided_by="session:asker", decided_session="asker")
    ok2, why2, _ = _verdict(repo, "ASK-8")
    assert not ok2 and "same actor that requested" in why2


def test_a_grant_that_the_cap_did_not_need_is_not_consumed(tmp_path, grants):
    repo = l_repo(tmp_path)
    _fixture_grant(grants, "ASK-9", issue_runner._worktree_tree(repo))
    ok, _, gid = _verdict(repo, "ASK-9", current=0, cap=1)
    assert ok and gid is None


def test_a_claim_on_a_grant_records_its_id_and_the_next_claim_cannot_reuse_it(tmp_path, grants, capsys):
    repo = l_repo(tmp_path)
    assert claim(repo, "adversarial").returncode == 0           # round 1 of 1, no grant needed
    finish(repo, "adversarial")
    paths = issue_runner.Paths(repo)
    issue_id = issue_runner._read_state(paths)["issue_id"]
    _fixture_grant(grants, issue_id, issue_runner._worktree_tree(repo))
    ns = types.SimpleNamespace(kind="adversarial", dry=False)
    assert issue_runner.cmd_record_review(paths, ns) == 0       # round 2, lifted by the grant
    log = issue_runner._read_state(paths)["review_log"]
    assert [e.get("grant") for e in log] == [None, "grant-1"], "the claim records which grant it used"
    finish(repo, "adversarial")
    assert issue_runner.cmd_record_review(paths, ns) == 2       # round 3: the grant is spent
    assert "already used" in capsys.readouterr().err


def test_cap_evidence_reads_the_delta(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo, "adversarial").returncode == 0
    out = json.loads(_issue(repo, "cap-evidence", "--kind", "adversarial").stdout)
    assert out["review_kind"] == "adversarial" and out["rounds_used"] == 1
    assert out["delta"] is False and out["digest"] == out["last_reviewed_digest"]
    (repo / "scripts" / "big.py").write_text(BIG + "\n# changed after the round\n")
    out2 = json.loads(_issue(repo, "cap-evidence", "--kind", "adversarial").stdout)
    assert out2["delta"] is True and out2["digest"] != out["digest"]


def test_no_env_var_name_is_read_by_the_runner():
    src = (DSSE / "issue_runner.py").read_text()
    assert 'os.environ.get(REVIEW_CAP_OVERRIDE_ENV' not in src
    assert "REVIEW_CAP_OVERRIDE_ENV =" not in src


# ---- b: later-round findings are filtered in code --------------------------------------

def test_a_later_round_records_only_delta_lines_and_logs_what_it_drops(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo).returncode == 0
    assert add_findings(repo, "codex-review", [{"severity": "major", "body": "round one defect",
                                                "affected_path": "scripts/big.py:5"}]).returncode == 0
    finish(repo)
    # A row on a FILE the last round still had a finding on is never dropped (the filter fails
    # toward keeping, PR #1079 round 1), so the far rows below cite a different file.
    big = repo / "scripts/big.py"
    big.write_text(big.read_text().replace("V99 = 99", "V99 = 9999"))   # file line 100 is the delta
    r2 = claim(repo)
    assert r2.returncode == 0, r2.stderr
    out = add_findings(repo, "codex-review", [
        {"severity": "major", "body": "the edited constant is wrong", "affected_path": "scripts/big.py:100"},
        {"severity": "major", "body": "an old line far from the edit is odd", "affected_path": "tests/test_tool.py:3"},
        {"severity": "blocker", "body": "a blocker far from the delta is kept", "affected_path": "tests/test_tool.py:3"},
    ])
    assert out.returncode == 0, out.stderr
    res = json.loads(out.stdout)
    assert res["added"] == 2 and res["dropped"] == 1
    round2 = [f["body"] for f in findings(repo) if f.get("review_round") == 2]
    assert round2 == ["the edited constant is wrong", "a blocker far from the delta is kept"]
    assert "dropped (round 2, cites no line of the delta)" in out.stderr
    log = next((repo / ".claude/state/review").glob("*-dropped.jsonl")).read_text()
    assert "an old line far from the edit is odd" in log


def test_round_one_records_every_finding(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo).returncode == 0
    out = add_findings(repo, "codex-review", [
        {"severity": "major", "body": "far a", "affected_path": "scripts/big.py:7"},
        {"severity": "minor", "body": "far b", "affected_path": "scripts/big.py:150"}])
    assert json.loads(out.stdout)["dropped"] == 0 and len(findings(repo)) == 2


def test_a_findings_add_with_no_claimed_round_is_not_filtered(tmp_path):
    # Unclaimed means no round context: the legacy path. complete-review still refuses
    # without a claim, so no receipt can rest on this.
    repo = l_repo(tmp_path)
    out = add_findings(repo, "codex-review", [{"severity": "major", "body": "x",
                                               "affected_path": "scripts/big.py:7"}])
    assert out.returncode == 0 and json.loads(out.stdout)["dropped"] == 0


def test_the_twin_is_byte_identical():
    prd = DSSE.parents[1] / "prd-os/scripts/review_discipline.py"
    assert prd.read_bytes() == (DSSE / "review_discipline.py").read_bytes()
