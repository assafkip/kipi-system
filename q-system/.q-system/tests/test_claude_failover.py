"""claude_failover: a limit on one login runs once on the other, nothing else does (ASK-6053).

RULE-2026-11-30-S: "Whenever one of them runs out, the other one should be the one to run on
as a backup." The stub `claude` answers by which login it runs under (CLAUDE_CONFIG_DIR), so
each test reads which login answered from the stub's own call log. The bots dir and the
failover log are tmp_path paths: no test reads ~/.claude-bots or writes the live log.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import claude_failover as cf  # noqa: E402

# The live text, measured 2026-11-30 on the bots login.
WEEKLY = "You've hit your weekly limit · resets Dec 1 at 1pm (America/Los_Angeles)"

STUB = r"""#!/bin/bash
login=default; [ -n "${CLAUDE_CONFIG_DIR:-}" ] && login=bots
echo "$login" >> "$STUB_CALLS"
[ -n "${ANTHROPIC_API_KEY:-}" ] && echo "key-leaked" >> "$STUB_CALLS"
if [ "$login" = bots ]; then mode="${STUB_BOTS:-ok}"; else mode="${STUB_DEFAULT:-ok}"; fi
case "$mode" in
  ok) echo "answer from $login" ;;
  weekly) echo "$STUB_WEEKLY"; exit 1 ;;
  json429) echo '{"type":"result","is_error":true,"api_error_status":429,"result":"x"}' ;;
  auth) echo "Invalid API key · Please run /login" >&2; exit 1 ;;
  refuse) echo "I can't help with that."; exit 1 ;;
  empty) exit 0 ;;
esac
"""


@pytest.fixture
def rig(tmp_path, monkeypatch):
    stub = tmp_path / "claude"
    stub.write_text(STUB)
    stub.chmod(0o755)
    bots = tmp_path / "bots-login"
    bots.mkdir()
    calls = tmp_path / "calls.log"
    log = tmp_path / "failover.jsonl"
    monkeypatch.setenv("KIPI_BOTS_CONFIG_DIR", str(bots))
    monkeypatch.setenv("KIPI_CLAUDE_FAILOVER_LOG", str(log))
    monkeypatch.setenv("STUB_CALLS", str(calls))
    monkeypatch.setenv("STUB_WEEKLY", WEEKLY)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-reach-the-child")

    class Rig:
        pass
    r = Rig()
    r.stub, r.bots, r.log, r.tmp = str(stub), bots, log, tmp_path
    r.calls = lambda: calls.read_text().split() if calls.exists() else []
    r.rows = lambda: [json.loads(x) for x in log.read_text().splitlines()]
    return r


def _run(r, **kw):
    return cf.run([r.stub, "-p", "x"], caller="t", capture_output=True, text=True, **kw)


def test_weekly_limit_on_default_runs_on_bots(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    p = _run(rig)
    assert (p.returncode, p.stdout.strip()) == (0, "answer from bots")
    assert rig.calls() == ["default", "bots"]
    row, = rig.rows()
    assert (row["login"], row["failover_from"], row["limited"]) == ("bots", "default", ["default"])
    assert "@" not in json.dumps(row)


def test_limit_on_bots_runs_on_default(rig, monkeypatch):
    monkeypatch.setenv("STUB_BOTS", "weekly")
    p = _run(rig, env={**os.environ, "CLAUDE_CONFIG_DIR": str(rig.bots)})
    assert p.stdout.strip() == "answer from default"
    assert rig.calls() == ["bots", "default"]


def test_json_429_is_a_limit(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "json429")
    assert _run(rig).stdout.strip() == "answer from bots"


@pytest.mark.parametrize("mode", ["auth", "refuse", "empty"])
def test_not_a_limit_is_not_retried(rig, monkeypatch, mode):
    monkeypatch.setenv("STUB_DEFAULT", mode)
    _run(rig)
    assert rig.calls() == ["default"]
    assert rig.rows()[0]["login"] == "default"


def test_both_limited_says_so(rig, monkeypatch, capsys):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    monkeypatch.setenv("STUB_BOTS", "weekly")
    p = _run(rig)
    assert p.returncode == 1 and rig.calls() == ["default", "bots"]
    assert rig.rows()[0]["failover"] == "exhausted"
    assert "both logins limited" in capsys.readouterr().err


def test_no_bots_login_on_this_machine_no_retry(rig, monkeypatch):
    monkeypatch.setenv("KIPI_BOTS_CONFIG_DIR", str(rig.tmp / "absent"))
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    _run(rig)
    assert rig.calls() == ["default"]
    assert rig.rows()[0]["failover"] == "no other login"


def test_check_applies_to_the_answer_not_the_limited_first_run(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    assert _run(rig, check=True).returncode == 0


def test_the_api_key_never_reaches_a_login_run(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    _run(rig)
    assert "key-leaked" not in rig.calls()


def test_shell_door_fails_over(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    p = subprocess.run(["bash", str(SCRIPTS / "claude-failover.sh"), "--caller", "t", "--",
                        rig.stub, "-p", "x"], capture_output=True, text=True)
    assert (p.returncode, p.stdout.strip()) == (0, "answer from bots")


def test_shell_door_both_limited_prints_only_the_limit_line(rig, monkeypatch):
    # The worker reads a 2>&1 capture holding only the limit line as an outage; one
    # extra line charged the issue an attempt (test-worker-env-halt.sh, round 1).
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    monkeypatch.setenv("STUB_BOTS", "weekly")
    p = subprocess.run(["bash", str(SCRIPTS / "claude-failover.sh"), "--caller", "t", "--",
                        rig.stub, "-p", "x"], capture_output=True, text=True)
    assert (p.returncode, p.stdout, p.stderr) == (1, WEEKLY + "\n", "")
    assert rig.rows()[0]["failover"] == "exhausted"


def test_fleet_claude_plan_branch_fails_over(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    env = {**os.environ, "KIPI_FLEET_API_KEYS": "0", "KIPI_CLAUDE_BIN": rig.stub}
    p = subprocess.run(["bash", str(SCRIPTS / "fleet-claude.sh"), "-p", "x"],
                       capture_output=True, text=True, env=env)
    assert (p.returncode, p.stdout.strip()) == (0, "answer from bots")


def test_fleet_door_plan_branches_fail_over(rig, monkeypatch):
    import fleet_door
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    env = {**os.environ, "KIPI_FLEET_API_KEYS": "0"}
    p = fleet_door.run([rig.stub, "-p", "x"], "t", env=env, capture_output=True, text=True)
    assert p.stdout.strip() == "answer from bots"
    env.pop("KIPI_FLEET_API_KEYS")
    env.pop("KIPI_FLEET_KEY_SLOT", None)
    env.pop("KIPI_FLEET_RUN", None)
    p = fleet_door.run_for_caller([rig.stub, "-p", "x"], "t", env=env,
                                  capture_output=True, text=True)
    assert p.stdout.strip() == "answer from bots"


def test_classifier_reads_the_measured_text_and_not_an_answer():
    done = subprocess.CompletedProcess
    assert cf.is_limit(done([], 1, WEEKLY, ""))
    assert cf.is_limit(done([], 1, "", "Claude AI usage limit reached|1764000000"))
    assert not cf.is_limit(done([], 0, "We discuss the rate limit here.", ""))
    assert not cf.is_limit(done([], 0, "ok", "approaching usage limit"))
