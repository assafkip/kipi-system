#!/usr/bin/env python3
"""A plain `gh pr merge --squash <n>` is allowed only on GitHub's own green (ASK-5997).

## The defect this pins

Consulting PR #701, 2026-11-30: `validate` and `kipi/reviewer-approved` both
success, mergeStateStatus CLEAN. GitHub refused `gh pr merge --auto` ("Pull
request is in clean status"), and merge-bypass-gate refused the plain merge. A
PR that went green before it was armed could never merge.

## How these run

Through the hook's stdin, with a FAKE `gh` first on PATH. The fake answers from
a scenario file and fails every call it does not recognise, so no case here can
reach GitHub, and an unrecognised call reads as "unknown", the deny direction.

REF HATCH: point KIPI_MBG_GATE at an older gate. Measured 2026-11-30:
  origin/main (pre-fix): 2 failed (the ALLOW case; the head-sha read), 7 passed.
  PR #974 round-1 build: 3 failed (status hiding a failed run, --merge/--rebase
  allowed, slow gh killed at the 5s hook timeout), 6 passed.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE = Path(os.environ.get("KIPI_MBG_GATE")
            or (HERE.parent / "scripts" / "merge-bypass-gate.py"))

HEAD = "a" * 40
OLD = "b" * 40

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
scen = json.load(open(os.environ["FAKE_GH_SCENARIO"]))
key = " ".join(sys.argv[1:])
with open(os.environ["FAKE_GH_SCENARIO"] + ".calls", "a") as fh:
    fh.write(key + "\n")
if scen.get("__sleep__"):
    import time
    time.sleep(scen["__sleep__"])
for prefix, body in scen.items():
    if key.startswith(prefix):
        print(json.dumps(body))
        sys.exit(0)
sys.stderr.write("fake gh: no answer for " + key + "\n")
sys.exit(1)
'''


def _ok_status(sha):
    return {"sha": sha, "total_count": 1,
            "statuses": [{"context": "kipi/reviewer-approved", "state": "success"}]}


def _ok_runs(sha):
    return {"total_count": 1, "check_runs": [
        {"id": 7, "name": "validate", "head_sha": sha, "status": "completed",
         "conclusion": "success", "app": {"id": 15368}}]}


def _green_scenario():
    return {
        "pr view 701 --json": {"state": "OPEN", "headRefOid": HEAD,
                               "baseRefName": "main", "mergeStateStatus": "CLEAN"},
        "api repos/{owner}/{repo}/branches/main/protection/required_status_checks": {
            "contexts": ["validate", "kipi/reviewer-approved"],
            "checks": [{"context": "validate", "app_id": 15368},
                       {"context": "kipi/reviewer-approved", "app_id": None}]},
        f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/status": _ok_status(HEAD),
        f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/check-runs": _ok_runs(HEAD),
    }


def _run(tmp_path: Path, scenario: dict, command: str):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH, encoding="utf-8")
    gh.chmod(0o755)
    scen = tmp_path / "scenario.json"
    scen.write_text(json.dumps(scenario), encoding="utf-8")
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
               FAKE_GH_SCENARIO=str(scen))
    payload = json.dumps({"tool_name": "Bash", "cwd": str(tmp_path),
                          "tool_input": {"command": command}})
    proc = subprocess.run([sys.executable, str(GATE)], input=payload, env=env,
                          capture_output=True, text=True, timeout=60)
    out = proc.stdout.strip()
    decision = json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None
    calls_file = Path(str(scen) + ".calls")
    calls = calls_file.read_text().splitlines() if calls_file.exists() else []
    return decision, out, calls


PLAIN = "gh pr merge --squash 701"


def test_clean_and_all_required_success_on_head_is_allowed(tmp_path):
    decision, out, calls = _run(tmp_path, _green_scenario(), PLAIN)
    assert decision is None, out
    # The required list was READ from protection, not assumed.
    assert any("required_status_checks" in c for c in calls), calls


def test_one_required_check_pending_is_denied(tmp_path):
    s = _green_scenario()
    s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/status"] = {
        "sha": HEAD, "total_count": 1,
        "statuses": [{"context": "kipi/reviewer-approved", "state": "pending"}]}
    decision, out, _ = _run(tmp_path, s, PLAIN)
    assert decision == "deny", out
    assert "may not outrank a required check" in out


def test_success_on_an_older_sha_but_not_on_head_is_denied(tmp_path):
    """Green on OLD, a real in-progress run on HEAD (a push after review).

    The fake answers OLD green on purpose, so a gate that looked up any sha but
    the current head would ALLOW here. The second assert pins that the head was
    the sha actually read (PR #974 r1: the old guard could not fail).
    """
    s = _green_scenario()
    s[f"api repos/{{owner}}/{{repo}}/commits/{OLD}/status"] = _ok_status(OLD)
    s[f"api repos/{{owner}}/{{repo}}/commits/{OLD}/check-runs"] = _ok_runs(OLD)
    s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/check-runs"] = {
        "total_count": 1, "check_runs": [
            {"id": 9, "name": "validate", "head_sha": HEAD, "status": "in_progress",
             "conclusion": None, "app": {"id": 15368}}]}
    decision, out, calls = _run(tmp_path, s, PLAIN)
    assert decision == "deny", out
    assert any(HEAD in c and "/check-runs" in c for c in calls), calls


def test_a_success_status_does_not_hide_a_failed_same_name_run(tmp_path):
    s = _green_scenario()
    runs = _ok_runs(HEAD)
    runs["check_runs"].append(
        {"id": 8, "name": "kipi/reviewer-approved", "head_sha": HEAD,
         "status": "completed", "conclusion": "failure", "app": {"id": 1}})
    runs["total_count"] = 2
    s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/check-runs"] = runs
    decision, out, _ = _run(tmp_path, s, PLAIN)
    assert decision == "deny", out


def test_merge_commit_and_rebase_stay_denied_even_when_green(tmp_path):
    for cmd in ("gh pr merge --merge 701", "gh pr merge --rebase 701",
                "gh pr merge 701"):
        decision, out, _ = _run(tmp_path, _green_scenario(), cmd)
        assert decision == "deny", (cmd, out)


def test_a_slow_github_still_ends_in_a_deny_inside_the_hook_timeout(tmp_path):
    """Every gh call sleeps 1.9s: the round-1 build was killed at 5s here and
    emitted nothing, taking a chained push to main with it (PR #974 r1)."""
    import time
    s = _green_scenario()
    s["__sleep__"] = 1.9
    t0 = time.monotonic()
    decision, out, _ = _run(tmp_path, s, PLAIN + " && git push origin main")
    elapsed = time.monotonic() - t0
    assert decision == "deny", out
    assert elapsed < 4.8, f"hook took {elapsed:.2f}s against a 5s timeout"


def test_lookup_error_is_denied(tmp_path):
    s = _green_scenario()
    del s["api repos/{owner}/{repo}/branches/main/protection/required_status_checks"]
    decision, out, _ = _run(tmp_path, s, PLAIN)
    assert decision == "deny", out


def test_admin_is_denied_even_when_github_is_green(tmp_path):
    decision, out, calls = _run(tmp_path, _green_scenario(),
                                "gh pr merge --squash --admin 701")
    assert decision == "deny", out
    assert calls == [], "an --admin merge must be refused before any lookup"


def test_env_prefix_is_denied_even_when_github_is_green(tmp_path):
    decision, out, _ = _run(tmp_path, _green_scenario(),
                            "GH_REPO=x/y gh pr merge --squash 701")
    assert decision == "deny", out
