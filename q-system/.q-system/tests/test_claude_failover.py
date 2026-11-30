"""claude_failover: a limit on one login moves the work to the other, nothing else does (ASK-6053).

RULE-2026-11-30-S: "Whenever one of them runs out, the other one should be the one to run on
as a backup." The stub `claude` answers by which login it runs under (CLAUDE_CONFIG_DIR), so
each test reads which login ran from the stub's own call log. Both login dirs, the state and
the log are tmp_path paths: no test reads ~/.claude-bots or writes a live file.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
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
  weekly0) echo "$STUB_WEEKLY"; exit 0 ;;
  slowlimit) sleep 1.2; echo "$STUB_WEEKLY"; exit 1 ;;
  json429) echo '{"type":"result","is_error":true,"api_error_status":429,"result":"x"}' ;;
  forbid) echo "API Error: 403 model not available on this account"; exit 1 ;;
  auth) echo "Invalid API key · Please run /login" >&2; exit 1 ;;
  refuse) echo "I can't help with that."; exit 1 ;;
  mention) echo "Done. The client retries on a rate limit, see retry.py."; exit 0 ;;
  empty) exit 0 ;;
  slow) echo "agent line 1"; sleep 5; echo "agent line 2" ;;
esac
"""


@pytest.fixture
def rig(tmp_path, monkeypatch):
    stub = tmp_path / "claude"
    stub.write_text(STUB)
    stub.chmod(0o755)
    for d in ("bots-login", "default-login"):
        (tmp_path / d).mkdir()
    calls = tmp_path / "calls.log"
    log = tmp_path / "failover.jsonl"
    monkeypatch.setenv("KIPI_BOTS_CONFIG_DIR", str(tmp_path / "bots-login"))
    monkeypatch.setenv("KIPI_DEFAULT_CONFIG_DIR", str(tmp_path / "default-login"))
    monkeypatch.setenv("KIPI_CLAUDE_FAILOVER_LOG", str(log))
    monkeypatch.setenv("KIPI_CLAUDE_LOGIN_STATE", str(tmp_path / "state.json"))
    monkeypatch.setenv("STUB_CALLS", str(calls))
    monkeypatch.setenv("STUB_WEEKLY", WEEKLY)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-reach-the-child")

    class Rig:
        pass
    r = Rig()
    r.stub, r.bots, r.log, r.tmp = str(stub), tmp_path / "bots-login", log, tmp_path
    r.calls = lambda: calls.read_text().split() if calls.exists() else []
    r.rows = lambda: [json.loads(x) for x in log.read_text().splitlines()]
    r.reset = lambda: calls.unlink() if calls.exists() else None
    return r


def _run(r, **kw):
    return cf.run([r.stub, "-p", "x"], caller="t", capture_output=True, text=True, **kw)


def _shell(r, *extra, script="claude-failover.sh", env=None):
    argv = ["bash", str(SCRIPTS / script)]
    if script == "claude-failover.sh":
        argv += ["--caller", "t", *extra, "--", r.stub]
    return subprocess.run(argv + ["-p", "x"], capture_output=True, text=True, env=env)


# ----------------------------------------------------------- python replay ----
def test_weekly_limit_on_default_answers_on_bots(rig, monkeypatch, capsys):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    p = _run(rig)
    assert (p.returncode, p.stdout.strip()) == (0, "answer from bots")
    assert rig.calls() == ["default", "bots"]
    row, = rig.rows()
    assert (row["login"], row["failover_from"], row["limited"]) == ("bots", "default", ["default"])
    assert "@" not in json.dumps(row)
    assert "answered on bots" in capsys.readouterr().err


def test_limit_on_bots_answers_on_default(rig, monkeypatch):
    monkeypatch.setenv("STUB_BOTS", "weekly")
    p = _run(rig, env={**os.environ, "CLAUDE_CONFIG_DIR": str(rig.bots)})
    assert p.stdout.strip() == "answer from default"
    assert rig.calls() == ["bots", "default"]


def test_json_429_is_a_limit(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "json429")
    assert _run(rig).stdout.strip() == "answer from bots"


def test_the_measured_exit_0_limit_is_a_limit(rig, monkeypatch):
    # ASK-873: on 2026-08-15 every run printed the weekly-limit line and exited 0.
    monkeypatch.setenv("STUB_DEFAULT", "weekly0")
    assert _run(rig).stdout.strip() == "answer from bots"


@pytest.mark.parametrize("mode", ["auth", "refuse", "empty", "forbid", "mention"])
def test_not_a_limit_is_not_retried(rig, monkeypatch, mode):
    monkeypatch.setenv("STUB_DEFAULT", mode)
    _run(rig)
    assert rig.calls() == ["default"]


def test_a_retry_that_fails_otherwise_keeps_the_limit_evidence(rig, monkeypatch, capsys):
    # Round 1 major 3: B's 403 replaced A's limit line and the outage detector went blind.
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    monkeypatch.setenv("STUB_BOTS", "forbid")
    p = _run(rig)
    assert p.stdout.strip() == WEEKLY
    assert rig.rows()[0]["failover"] == "retry failed, limit kept"


def test_both_limited_says_so(rig, monkeypatch, capsys):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    monkeypatch.setenv("STUB_BOTS", "weekly")
    p = _run(rig)
    assert p.returncode == 1 and rig.calls() == ["default", "bots"]
    assert rig.rows()[0]["failover"] == "exhausted"
    assert "both logins limited" in capsys.readouterr().err


def test_no_other_login_on_this_machine_no_retry_either_way(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    monkeypatch.setenv("STUB_BOTS", "weekly")
    monkeypatch.setenv("KIPI_BOTS_CONFIG_DIR", str(rig.tmp / "absent"))
    _run(rig)
    assert rig.calls() == ["default"]
    rig.reset()
    monkeypatch.setenv("KIPI_BOTS_CONFIG_DIR", str(rig.bots))
    monkeypatch.setenv("KIPI_DEFAULT_CONFIG_DIR", str(rig.tmp / "absent"))
    monkeypatch.setenv("KIPI_CLAUDE_LOGIN_STATE", str(rig.tmp / "state2.json"))
    _run(rig, env={**os.environ, "CLAUDE_CONFIG_DIR": str(rig.bots)})
    assert rig.calls() == ["bots"]


def test_the_replay_stays_inside_the_callers_timeout(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "slowlimit")
    t0 = time.monotonic()
    _run(rig, timeout=1.8)
    assert rig.calls() == ["default"] and time.monotonic() - t0 < 1.8
    assert rig.rows()[0]["failover"] == "no time left"


def test_check_applies_to_the_answer_not_the_limited_first_run(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    assert _run(rig, check=True).returncode == 0


def test_the_api_key_never_reaches_a_login_run(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    _run(rig)
    assert "key-leaked" not in rig.calls()


def test_a_limit_mark_starts_the_next_run_on_the_other_login(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    _run(rig)
    rig.reset()
    _run(rig)
    assert rig.calls() == ["bots"]


# ------------------------------------------------------------ shell door ----
def test_shell_door_never_replays_and_the_next_run_starts_on_the_other_login(rig, monkeypatch):
    # Round 1 major 2: the worker's agent posts to Linear and opens PRs; a replay repeats
    # them. The limited run's bytes come back untouched (the worker's outage halt reads
    # them), and the NEXT run goes to the login that has usage.
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    p = _shell(rig)
    assert (p.returncode, p.stdout, p.stderr) == (1, WEEKLY + "\n", "")
    assert rig.calls() == ["default"]
    rig.reset()
    p = _shell(rig)
    assert (p.returncode, p.stdout.strip(), rig.calls()) == (0, "answer from bots", ["bots"])


def test_shell_door_exit_0_limit_is_marked_and_passed_through(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly0")
    p = _shell(rig)
    assert (p.returncode, p.stdout) == (0, WEEKLY + "\n")
    assert rig.rows()[0]["failover"] == "next run"


def test_shell_door_streams_so_a_killed_run_keeps_its_bytes(rig, monkeypatch, tmp_path):
    # Round 1 major 4: a buffered front end left 0 bytes when run_bounded killed it.
    monkeypatch.setenv("STUB_DEFAULT", "slow")
    out = tmp_path / "out.txt"
    with open(out, "wb") as fh:
        proc = subprocess.Popen(["bash", str(SCRIPTS / "claude-failover.sh"), "--caller", "t",
                                 "--", rig.stub, "-p", "x"], stdout=fh,
                                stderr=subprocess.STDOUT, start_new_session=True)
        time.sleep(1.5)
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=10)
    assert out.read_text() == "agent line 1\n"


def test_shell_door_replay_is_opt_in(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    p = _shell(rig, "--replay")
    assert (p.returncode, p.stdout.strip(), rig.calls()) == (0, "answer from bots", ["default", "bots"])


def test_fleet_claude_plan_branch_routes_to_the_door(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    env = {**os.environ, "KIPI_FLEET_API_KEYS": "0", "KIPI_CLAUDE_BIN": rig.stub}
    assert _shell(rig, script="fleet-claude.sh", env=env).stdout == WEEKLY + "\n"
    assert _shell(rig, script="fleet-claude.sh", env=env).stdout.strip() == "answer from bots"


def test_fleet_claude_without_the_helper_refuses_by_name(rig, tmp_path):
    lone = tmp_path / "lone"
    lone.mkdir()
    shutil.copy(SCRIPTS / "fleet-claude.sh", lone / "fleet-claude.sh")
    p = subprocess.run(["bash", str(lone / "fleet-claude.sh"), "-p", "x"], capture_output=True,
                       text=True, env={**os.environ, "KIPI_FLEET_API_KEYS": "0",
                                       "KIPI_CLAUDE_BIN": rig.stub})
    assert p.returncode == 4 and "claude_failover.py is missing" in p.stderr
    assert rig.calls() == []


def test_fleet_door_plan_branches_fail_over(rig, monkeypatch):
    import fleet_door
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    env = {**os.environ, "KIPI_FLEET_API_KEYS": "0"}
    p = fleet_door.run([rig.stub, "-p", "x"], "t", env=env, capture_output=True, text=True)
    assert p.stdout.strip() == "answer from bots"
    for k in ("KIPI_FLEET_API_KEYS", "KIPI_FLEET_KEY_SLOT", "KIPI_FLEET_RUN"):
        env.pop(k, None)
    p = fleet_door.run_for_caller([rig.stub, "-p", "x"], "t", env=env,
                                  capture_output=True, text=True)
    assert p.stdout.strip() == "answer from bots"


def test_a_stub_binary_never_touches_the_live_files(rig, monkeypatch):
    # Shell tests run the worker with a stub claude and none of these seams set.
    for k in ("KIPI_CLAUDE_FAILOVER_LOG", "KIPI_CLAUDE_LOGIN_STATE", "PYTEST_CURRENT_TEST"):
        monkeypatch.delenv(k, raising=False)
    assert cf._live_path("KIPI_CLAUDE_LOGIN_STATE", "~/x", [rig.stub]) is None


def test_classifier_reads_the_measured_text_and_not_an_answer():
    done = subprocess.CompletedProcess
    assert cf.is_limit(done([], 1, WEEKLY, ""))
    assert cf.is_limit(done([], 0, WEEKLY + "\n", ""))
    assert cf.is_limit(done([], 1, "", "Claude AI usage limit reached|1764000000"))
    assert not cf.is_limit(done([], 0, "We discuss the rate limit here.\nAnd more.", ""))
    assert not cf.is_limit(done([], 0, "ok", "approaching usage limit"))
