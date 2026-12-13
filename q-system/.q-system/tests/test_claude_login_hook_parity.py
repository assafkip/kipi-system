"""Enforcer for ASK-6072: every Claude login carries every gate hook of every other one.

RULE-2026-11-30-S: "Whenever one of them runs out, the other one should be the one to run
on as a backup." claude_failover.may_switch refuses to move a tool-using run to a login
that lacks a gate hook of the current one, because a config dir is the user settings
layer: measured 2026-11-30, ~/.claude-bots and ~/.claude-routines each carried 1 hook to
the default's 37, so a failover would have run the worker with destructive-op-deny,
linear_gate and rule_gate off. The backup only works while the hook sets match; this
file makes a drift red instead of a silent "not switched" row.

Two layers. The fixture tests run everywhere (CI has no backup login) and prove the
check catches drift. The live test reads this machine's logins and runs only when
KIPI_LIVE_LOGIN_PARITY=1, so no default run touches a live settings file; the same
parity() read is `python3 q-system/.q-system/scripts/claude_failover.py --parity`.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import claude_failover as cf  # noqa: E402

# Shapes of the real gate commands, with no machine path (this repo is public).
GATES = ["bash hooks/destructive-op-deny.sh", "python3 hooks/linear_gate.py",
         "python3 hooks/outbound_gate.py", "python3 hooks/rule_gate.py"]


def _settings(d, commands, extra=None):
    d.mkdir(parents=True, exist_ok=True)
    body = {"hooks": {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command", "command": c} for c in commands]}]}}
    body.update(extra or {})
    (d / "settings.json").write_text(json.dumps(body))
    return str(d)


@pytest.fixture
def logins(tmp_path, monkeypatch):
    default = _settings(tmp_path / ".claude", GATES)
    bots = _settings(tmp_path / ".claude-bots", GATES, {"theme": "dark"})
    routines = _settings(tmp_path / ".claude-routines", GATES)
    listing = tmp_path / "claude-accounts.json"
    listing.write_text(json.dumps({"accounts": [bots, routines, default]}))
    monkeypatch.setenv("KIPI_CLAUDE_ACCOUNTS", str(listing))
    monkeypatch.setenv("KIPI_DEFAULT_CONFIG_DIR", default)
    return tmp_path


def _cli():
    return subprocess.run([sys.executable, str(SCRIPTS / "claude_failover.py"), "--parity"],
                          capture_output=True, text=True, env=dict(os.environ))


def test_matching_logins_have_no_gap(logins):
    assert cf.parity() == []
    p = _cli()
    assert p.returncode == 0, p.stdout + p.stderr
    assert p.stdout.strip() == "ok: every login carries the same gate hooks"


def test_a_backup_login_missing_a_gate_is_red(logins):
    # The measured 2026-11-30 shape: the backups hold one unrelated hook, no gates.
    _settings(logins / ".claude-bots", ["python3 hooks/new-view-gate.py"])
    problems = cf.parity()
    assert "bots lacks 4 gate hook(s) of default" in problems
    assert "routines lacks 1 gate hook(s) of bots" in problems  # bots' extra hook
    assert not any(x.endswith("of default") and x.startswith("routines") for x in problems)
    p = _cli()
    assert p.returncode == 1
    assert "bots lacks 4 gate hook(s) of default" in p.stdout


def test_an_extra_hook_on_a_backup_is_drift_because_the_walk_can_start_there(logins):
    # PR #968 round 1: default -> backup only was green while may_switch refused
    # routines -> bots. The walk starts on the caller's login, which may be a backup.
    _settings(logins / ".claude-routines", GATES + ["python3 hooks/extra.py"])
    problems = cf.parity()
    assert "bots lacks 1 gate hook(s) of routines" in problems
    assert "default lacks 1 gate hook(s) of routines" in problems
    assert cf.may_switch(["claude", "-p", "x"], str(logins / ".claude-routines"),
                         str(logins / ".claude-bots"))


@pytest.mark.parametrize("which,name", [(".claude", "default"), (".claude-bots", "bots")])
def test_an_unreadable_login_is_red_and_named(logins, which, name):
    # Round 1: an unreadable default was blamed on every backup.
    (logins / which / "settings.json").write_text("{not json")
    assert cf.parity() == ["%s: settings.json unreadable" % name]
    assert _cli().returncode == 1


@pytest.mark.parametrize("listing", ["missing-dirs", "unreadable"])
def test_no_backup_login_is_red_not_silent(logins, listing):
    # Round 1 major: no backup at all printed nothing and exited 0.
    f = logins / "claude-accounts.json"
    if listing == "unreadable":
        f.write_text("{not json")
    else:
        f.write_text(json.dumps({"accounts": [str(logins / "gone-a"), str(logins / "gone-b")]}))
    assert cf.parity() == ["no backup login listed in claude-accounts.json exists on this machine"]
    p = _cli()
    assert p.returncode == 1 and "no backup login" in p.stdout


def test_parity_is_honoured_next_to_another_argument(logins):
    p = subprocess.run([sys.executable, str(SCRIPTS / "claude_failover.py"), "--caller", "t",
                        "--parity"], capture_output=True, text=True, env=dict(os.environ))
    assert p.returncode == 0, p.stderr


def test_a_parity_token_inside_the_wrapped_command_is_not_ours(logins, tmp_path):
    # Round 2: a `--parity` in the claude command line replaced the model run.
    stub = tmp_path / "echo-claude"
    stub.write_text("#!/bin/bash\necho ran \"$@\"\n")
    stub.chmod(0o755)
    p = subprocess.run([sys.executable, str(SCRIPTS / "claude_failover.py"), "--caller", "t",
                        "--", str(stub), "-p", "x", "--parity"], capture_output=True, text=True,
                       env=dict(os.environ, KIPI_CLAUDE_FAILOVER_LOG=str(tmp_path / "f.jsonl"),
                                KIPI_CLAUDE_LOGIN_STATE=str(tmp_path / "s.json")),
                       stdin=subprocess.DEVNULL)
    assert p.stdout.strip() == "ran -p x --parity", p.stdout + p.stderr


def test_a_missing_settings_file_is_named_missing_not_unreadable(logins):
    (logins / ".claude-bots" / "settings.json").unlink()
    assert cf.parity() == ["bots: settings.json missing"]


def test_two_logins_sharing_a_label_are_still_compared(logins):
    # Round 2 nit: pairs were keyed by label, so same-basename dirs were skipped.
    twin = _settings(logins / "other" / ".claude-bots", [])
    problems = cf.parity(listed=[str(logins / ".claude-bots"), twin])
    assert "bots lacks 4 gate hook(s) of bots" in problems


def test_the_output_names_logins_never_paths(logins):
    _settings(logins / ".claude-bots", [])
    (logins / ".claude-routines" / "settings.json").write_text("{not json")
    out = _cli().stdout
    assert out and str(logins) not in out and "/" not in out


@pytest.mark.skipif(os.environ.get("KIPI_LIVE_LOGIN_PARITY") != "1",
                    reason="live logins are read only on request (KIPI_LIVE_LOGIN_PARITY=1)")
def test_live_logins_carry_each_others_gate_hooks(monkeypatch):
    monkeypatch.delenv("KIPI_CLAUDE_ACCOUNTS", raising=False)
    monkeypatch.delenv("KIPI_DEFAULT_CONFIG_DIR", raising=False)
    problems = cf.parity()
    assert not problems, "logins cannot fail over to each other: %s" % problems
