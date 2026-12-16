"""The extra-review-round decision run, in code (ASK-6627).

Founder 2026-12-15: a sudo command for him on every new PR is overkill; Sana decides, and
"this can't be only enforced in prose. Must be code". These tests are the red/green proof of
each rule. The decision run is faked at its two seams (`judge`, `evidence_fn`), so no test
calls a model, runs a runner against a live repo, or touches the real ~/.config ledger:
every ledger lives under tmp_path and is passed as --ledger-dir.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "q-system/.q-system/scripts/review-cap-decide.py"
PRD_RUNNER = ROOT / "plugins/prd-os/scripts/prd_runner.py"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


decide = _load(SCRIPT, "review_cap_decide_under_test")
grants = decide._load_grants_module(str(PRD_RUNNER))

DIGEST = "a" * 40
ASKER = {"CLAUDE_CODE_SESSION_ID": "session-asker"}


def evidence(**over):
    ev = {"subject_type": "issue", "subject": "ASK-1", "review_kind": "standard", "digest": DIGEST,
          "last_reviewed_digest": DIGEST, "delta": False, "rounds_used": 2,
          "open_findings": [{"id": "finding-3", "severity": "major"}]}
    ev.update(over)
    return ev


class Judge:
    """A fake decision run that records whether it was paid for."""

    def __init__(self, answer='{"decision": "GRANT", "reason": "finding-3 (major) is still open"}'):
        self.answer, self.calls = answer, 0

    def __call__(self, packet):
        self.calls += 1
        assert "finding-3" in packet or "open_findings" in packet, "the judge must see the evidence"
        return self.answer, None


def ask(tmp_path, ev, judge=None, env=ASKER, why="round 3 is needed"):
    judge = judge or Judge()
    rc = decide.run(["--subject", "issue", "--id", "ASK-1", "--review-kind", "standard", "--why", why,
                     "--runner", str(PRD_RUNNER), "--ledger-dir", str(tmp_path)],
                    env=env, judge=judge, evidence_fn=lambda *a: (ev, ""))
    return rc, judge


def rows(tmp_path, name):
    p = tmp_path / name
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


GRANTS, LOG = grants.GRANTS_FILENAME, grants.DECISIONS_FILENAME


def read(tmp_path, digest=DIGEST, used=(), subject="ASK-1", kind="standard"):
    return grants.read_grant(subject, kind, digest, used, str(tmp_path / GRANTS))


# ---- a valid Sana grant allows exactly one more round ------------------------------------

def test_a_valid_grant_is_written_logged_and_allows_one_round(tmp_path):
    rc, judge = ask(tmp_path, evidence())
    assert rc == 0 and judge.calls == 1
    g = rows(tmp_path, GRANTS)
    assert len(g) == 1 and g[0]["extra_rounds"] == 1 and g[0]["digest"] == DIGEST
    assert g[0]["evidence"]["open_findings"] == [{"id": "finding-3", "severity": "major"}]
    assert g[0]["requested_by"] != g[0]["decided_by"]
    assert g[0]["requested_session"] == "session-asker" and g[0]["decided_session"] != "session-asker"
    log = rows(tmp_path, LOG)
    assert [r["outcome"] for r in log] == ["granted"] and log[0]["reason"]
    rec, why = read(tmp_path)
    assert rec["id"] == g[0]["id"] and why == ""
    # one round: once a claim has recorded the grant id, it lifts nothing more
    assert read(tmp_path, used=(rec["id"],))[0] is None
    assert "already used" in read(tmp_path, used=(rec["id"],))[1]


# ---- a grant with no open blocker/major and no delta is refused --------------------------

@pytest.mark.parametrize("ev", [
    evidence(open_findings=[]),
    evidence(open_findings=[{"id": "finding-1", "severity": "minor"}, {"id": "finding-2", "severity": "nit"}]),
    evidence(open_findings=[{"severity": "major"}]),            # a finding with no id is not evidence
])
def test_no_open_blocker_or_major_and_no_delta_is_refused_without_paying_the_judge(tmp_path, ev):
    rc, judge = ask(tmp_path, ev)
    assert rc == 2 and judge.calls == 0
    assert not (tmp_path / GRANTS).exists()
    log = rows(tmp_path, LOG)
    assert log[0]["outcome"] == "refused" and "no open blocker or major" in log[0]["reason"]


def test_a_delta_alone_earns_a_grant_and_an_open_blocker_alone_too(tmp_path):
    rc, _ = ask(tmp_path, evidence(open_findings=[], delta=True))
    assert rc == 0
    other = tmp_path / "b"
    rc2, _ = ask(other, evidence(delta=False, open_findings=[{"id": "finding-9", "severity": "blocker"}]))
    assert rc2 == 0


# ---- the decision is not the asker's ------------------------------------------------------

def test_an_unidentified_requester_is_refused(tmp_path):
    rc, judge = ask(tmp_path, evidence(), env={})
    assert rc == 2 and judge.calls == 0 and not (tmp_path / GRANTS).exists()
    assert "unidentified" in rows(tmp_path, LOG)[0]["reason"]


def test_a_self_granted_record_is_refused_by_the_reader(tmp_path):
    ask(tmp_path, evidence())
    p = tmp_path / GRANTS
    rec = json.loads(p.read_text())
    rec["decided_by"], rec["decided_session"] = rec["requested_by"], rec["requested_session"]
    p.write_text(json.dumps(rec) + "\n")
    got, why = read(tmp_path)
    assert got is None and "same actor that requested" in why
    rec["decided_by"] = "decision-run:other"          # same SESSION, different label: still self
    p.write_text(json.dumps(rec) + "\n")
    assert "same session" in read(tmp_path)[1]


def test_the_decider_id_is_minted_by_the_script_not_taken_from_the_caller(tmp_path):
    with pytest.raises(SystemExit):
        decide.run(["--subject", "issue", "--id", "ASK-1", "--why", "x", "--decided-by", "me",
                    "--ledger-dir", str(tmp_path)], env=ASKER)
    rc, _ = ask(tmp_path, evidence(), env={"CLAUDE_CODE_SESSION_ID": "s1"})
    rc, _ = ask(tmp_path / "again", evidence(), env={"CLAUDE_CODE_SESSION_ID": "s1"})
    ids = {rows(tmp_path, GRANTS)[0]["decided_session"], rows(tmp_path / "again", GRANTS)[0]["decided_session"]}
    assert len(ids) == 2 and "s1" not in ids


# ---- a grant is bound to its id, kind and sha ---------------------------------------------

def test_a_grant_for_the_wrong_sha_id_or_kind_is_refused(tmp_path):
    ask(tmp_path, evidence())
    assert read(tmp_path, digest="b" * 40)[0] is None
    assert "another content digest" in read(tmp_path, digest="b" * 40)[1]
    assert read(tmp_path, digest="")[0] is None
    assert read(tmp_path, subject="ASK-2")[0] is None
    assert "another review kind" in read(tmp_path, kind="adversarial")[1]


def test_a_missing_ledger_grants_nothing(tmp_path):
    got, why = read(tmp_path)
    assert got is None and "no grant on file" in why


@pytest.mark.parametrize("field,value,fragment", [
    ("extra_rounds", 2, "exactly one round"),
    ("extra_rounds", True, "exactly one round"),
    ("reason", " ", "no reason"),
    ("evidence", None, "no evidence"),
    ("evidence", {"open_findings": [], "delta": False}, "no open blocker or major"),
    ("requested_by", "", "not recorded"),
    ("id", "", "no grant id"),
])
def test_a_malformed_grant_never_lifts_the_cap(tmp_path, field, value, fragment):
    ask(tmp_path, evidence())
    p = tmp_path / GRANTS
    rec = json.loads(p.read_text())
    rec[field] = value
    p.write_text(json.dumps(rec) + "\n")
    got, why = read(tmp_path)
    assert got is None and fragment in why


def test_one_grant_per_digest(tmp_path):
    assert ask(tmp_path, evidence())[0] == 0
    rc, judge = ask(tmp_path, evidence())
    assert rc == 2 and judge.calls == 0 and len(rows(tmp_path, GRANTS)) == 1
    assert "already exists" in rows(tmp_path, LOG)[-1]["reason"]


# ---- the judge can only narrow the gate ----------------------------------------------------

@pytest.mark.parametrize("answer", [
    '{"decision": "REFUSE", "reason": "re-reviewing for comfort"}',
    '{"decision": "grant", "reason": "lowercase is not a GRANT"}',
    '{"decision": "GRANT", "reason": ""}',
    '{"decision": "GRANT"}',
    "GRANT",
    "{not json",
])
def test_anything_but_an_exact_grant_with_a_reason_is_a_refusal(tmp_path, answer):
    rc, _ = ask(tmp_path, evidence(), judge=Judge(answer))
    assert rc == 2 and not (tmp_path / GRANTS).exists()
    assert rows(tmp_path, LOG)[0]["outcome"] == "refused"


def test_a_judge_that_cannot_answer_is_a_refusal(tmp_path):
    rc = decide.run(["--subject", "issue", "--id", "ASK-1", "--why", "x", "--runner", str(PRD_RUNNER),
                     "--ledger-dir", str(tmp_path)], env=ASKER,
                    judge=lambda packet: (None, "timeout after 180s"),
                    evidence_fn=lambda *a: (evidence(), ""))
    assert rc == 2 and not (tmp_path / GRANTS).exists()
    assert "did not answer" in rows(tmp_path, LOG)[0]["reason"]


def test_evidence_that_cannot_be_computed_is_a_refusal(tmp_path):
    rc = decide.run(["--subject", "issue", "--id", "ASK-1", "--why", "x", "--runner", str(PRD_RUNNER),
                     "--ledger-dir", str(tmp_path)], env=ASKER, judge=Judge(),
                    evidence_fn=lambda *a: (None, "evidence run exit 2"))
    assert rc == 2 and not (tmp_path / GRANTS).exists()


def test_every_refusal_and_grant_is_logged_with_a_reason(tmp_path):
    ask(tmp_path, evidence(open_findings=[]))
    ask(tmp_path, evidence())
    ask(tmp_path, evidence(), env={})
    log = rows(tmp_path, LOG)
    assert [r["outcome"] for r in log] == ["refused", "granted", "refused"]
    assert all(r["reason"].strip() and r["decided_by"] != r["requested_by"] for r in log)


# ---- only the decision script writes the ledger --------------------------------------------

def _tracked_sources():
    out = []
    for base in ("plugins", "q-system/.q-system/scripts", "q-system/.q-system/hooks"):
        for p in (ROOT / base).rglob("*"):
            if p.suffix in (".py", ".sh") and p.is_file() and "__pycache__" not in p.parts:
                out.append(p)
    return out


def test_only_the_decision_script_writes_the_ledger():
    names = ("review-cap-grants.jsonl", "review-cap-decisions.jsonl", "GRANTS_FILENAME", "DECISIONS_FILENAME")
    allowed_readers = {ROOT / "plugins/prd-os/scripts/review_cap_grants.py",
                       ROOT / "plugins/kipi-dsse/scripts/review_cap_grants.py", SCRIPT,
                       # ASK-6627: names the files to REFUSE writes to; it opens none.
                       ROOT / "q-system/.q-system/scripts/review-cap-ledger-guard.py"}
    touching = [p for p in _tracked_sources()
                if not p.name.startswith("test_") and not p.name.startswith("test-")
                and any(n in p.read_text(errors="replace") for n in names)]
    assert set(touching) <= allowed_readers, f"another file names the grant ledger: {set(touching) - allowed_readers}"
    write_open = re.compile(r"open\([^)]*[\"'][wax+]b?[\"']|\.write_text|\.write\(|os\.replace|shutil\.")
    for reader in allowed_readers - {SCRIPT, ROOT / "q-system/.q-system/scripts/review-cap-ledger-guard.py"}:
        assert not write_open.search(reader.read_text()), f"{reader} has a write path"
    assert write_open.search(SCRIPT.read_text()), "the decision script is the writer"


def test_the_two_reader_twins_are_byte_identical():
    a = (ROOT / "plugins/prd-os/scripts/review_cap_grants.py").read_bytes()
    assert a == (ROOT / "plugins/kipi-dsse/scripts/review_cap_grants.py").read_bytes()


def test_no_founder_command_or_privileged_path_is_left_in_code_or_docs():
    pat = re.compile(r"sudo|gate-locked/review-cap|read_cap_override|override_help|review-cap-override", re.I)
    scan = [ROOT / "plugins/prd-os/scripts/review_rounds.py", ROOT / "plugins/prd-os/scripts/review_cap_grants.py",
            ROOT / "plugins/prd-os/scripts/review_discipline.py", ROOT / "plugins/kipi-dsse/scripts/issue_runner.py",
            ROOT / "plugins/kipi-dsse/commands/issue-review.md", ROOT / "plugins/prd-os/commands/prd-review.md",
            ROOT / "plugins/kipi-dsse/commands/issue-closeout.md", ROOT / "plugins/kipi-dsse/commands/issue-amend.md",
            SCRIPT]
    live = {p.name: pat.findall(p.read_text()) for p in scan if pat.search(p.read_text())}
    assert not live, live


def test_the_ledger_default_ignores_the_home_env_var(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert str(tmp_path) not in grants.ledger_dir()
    assert grants.ledger_dir().endswith("/.config/kipi/review-cap")


def test_a_runner_without_a_grants_module_is_a_logged_refusal(tmp_path):
    # PR #1202 round 3 minor 3: the module load ran unguarded, so a runner with no
    # review_cap_grants.py beside it raised FileNotFoundError before any row was written.
    bare = tmp_path / "bare"
    bare.mkdir()
    runner = bare / "issue_runner.py"
    runner.write_text("")
    ledger = tmp_path / "ledger"
    rc = decide.run(["--subject", "issue", "--id", "ASK-1", "--why", "round 3 is needed",
                     "--runner", str(runner), "--repo-root", str(bare), "--ledger-dir", str(ledger)],
                    env=ASKER, judge=Judge(), evidence_fn=lambda *a: (_ev(), ""))
    assert rc == 2
    logged = rows(ledger, "review-cap-decisions.jsonl")
    assert len(logged) == 1 and logged[0]["outcome"] == "refused", logged
    assert "review_cap_grants" in logged[0]["reason"]
    assert not (ledger / "review-cap-grants.jsonl").exists()


def test_no_runner_found_is_a_logged_refusal(tmp_path, monkeypatch):
    monkeypatch.setattr(decide, "find_runner", lambda *a: "")
    ledger = tmp_path / "ledger"
    rc = decide.run(["--subject", "issue", "--id", "ASK-1", "--why", "x",
                     "--repo-root", str(tmp_path), "--ledger-dir", str(ledger)],
                    env=ASKER, judge=Judge(), evidence_fn=lambda *a: (_ev(), ""))
    assert rc == 2
    assert len(rows(ledger, "review-cap-decisions.jsonl")) == 1
