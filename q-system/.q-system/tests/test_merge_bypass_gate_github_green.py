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

REF HATCH: point KIPI_MBG_GATE at the pre-fix gate and the ALLOW case goes red
(measured 2026-11-30: 1 failed, 5 passed; the five DENY cases held before too,
which is the point of them).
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
    s = _green_scenario()
    # Green lives on OLD only. HEAD has no statuses and no runs.
    s[f"api repos/{{owner}}/{{repo}}/commits/{OLD}/status"] = _ok_status(OLD)
    s[f"api repos/{{owner}}/{{repo}}/commits/{OLD}/check-runs"] = _ok_runs(OLD)
    s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/status"] = {
        "sha": HEAD, "total_count": 0, "statuses": []}
    s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/check-runs"] = {
        "total_count": 0, "check_runs": []}
    decision, out, calls = _run(tmp_path, s, PLAIN)
    assert decision == "deny", out
    assert not any(OLD in c for c in calls), "the gate read a non-head sha"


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
