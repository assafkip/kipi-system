"""/issue-review rounds in code (ASK-6627, items b, c and d).

Founder 2026-12-15: "this can't be only enforced in prose. Must be code". Founder ruling
2026-11-14: "one review per issue through pr-review-agent.sh, a second round only for a
blocker or major, delta only."

Every fixture is a virgin tmp_path repo built by the same builder as test_size_class_depth
(an L change, so the standard cap is 2). The founder's cap record is read through
issue_runner._cap_override_reader; tests that need a grant call the in-process verdict with
a stub reader, and no test opens the real ~/.config.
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


# ---- c: a second round only after a recorded blocker or major -------------------------

def test_a_second_standard_round_is_refused_when_round_one_recorded_only_a_minor(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo).returncode == 0
    assert add_findings(repo, "codex-review", [{"severity": "minor", "body": "a nit",
                                                "affected_path": "scripts/big.py:5"}]).returncode == 0
    r = claim(repo)
    assert r.returncode == 2
    assert "blocker or major" in r.stderr and "only minor" in r.stderr
    assert _state(repo)["review_rounds"]["standard"] == 1, "a refused claim must not burn a round"


def test_a_second_round_is_refused_when_round_one_recorded_nothing(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo).returncode == 0
    r = claim(repo)
    assert r.returncode == 2 and "recorded no findings" in r.stderr


def test_control_a_second_round_is_allowed_after_a_recorded_major(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo).returncode == 0
    assert add_findings(repo, "codex-review", [{"severity": "major", "body": "real defect",
                                                "affected_path": "scripts/big.py:5"}]).returncode == 0
    r = claim(repo)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["round"] == 2


def test_dry_run_reports_the_same_refusal(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo).returncode == 0
    out = json.loads(_issue(repo, "record-review", "standard", "--dry").stdout)
    assert out["would_claim"] is False


# ---- d: the cap override is not an env var ---------------------------------------------

def test_the_old_env_var_no_longer_raises_the_cap(tmp_path):
    repo = l_repo(tmp_path)
    assert claim(repo, "adversarial").returncode == 0           # L: adversarial cap is 1
    r = claim(repo, "adversarial", env={"ISSUE_ALLOW_REVIEW_REPEAT": "1"})
    assert r.returncode == 2 and "review cap reached" in r.stderr
    assert "sudo" in r.stderr, "the refusal prints the one-time founder command"
    # And it does not tell the agent to set an env var.
    assert "ISSUE_ALLOW_REVIEW_REPEAT" not in r.stderr


def test_the_founder_record_raises_the_cap_and_waives_the_second_round_rule(tmp_path):
    repo = l_repo(tmp_path)
    paths = types.SimpleNamespace(findings_dir=tmp_path / "f")
    state = {"issue_id": "ASK-9"}
    issue_runner._cap_override_reader, saved = (lambda sid, kind: 1 if sid == "ASK-9" else 0), \
        issue_runner._cap_override_reader
    try:
        ok, _, extra = issue_runner._round_verdict(paths, state, "adversarial", 1, 1)
        assert ok and extra == 1
        ok2, why, _ = issue_runner._round_verdict(paths, {"issue_id": "ASK-OTHER"}, "adversarial", 1, 1)
        assert not ok2 and "review cap reached" in why
        # Past the grant, refused again.
        ok3, _, _ = issue_runner._round_verdict(paths, state, "adversarial", 2, 1)
        assert not ok3
    finally:
        issue_runner._cap_override_reader = saved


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
