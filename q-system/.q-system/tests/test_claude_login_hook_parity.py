"""Enforcer for ASK-6072: every backup Claude login carries every gate hook of the default.

RULE-2026-11-30-S: "Whenever one of them runs out, the other one should be the one to run
on as a backup." claude_failover.may_switch refuses to move a tool-using run to a login
that lacks a gate hook of the current one, because a config dir is the user settings
layer: measured 2026-11-30, ~/.claude-bots and ~/.claude-routines each carried 1 hook to
the default's 37, so a failover would have run the worker with destructive-op-deny,
linear_gate and rule_gate off. The backup only works while the hook sets match; this
file makes a drift red instead of a silent "not switched" row.

Two layers. The fixture tests run everywhere (CI has no backup login) and prove the
check catches drift. The live test reads this machine's logins and runs only when
KIPI_LIVE_LOGIN_PARITY=1, so no default run touches a live settings file; the same read
is `python3 q-system/.q-system/scripts/claude_failover.py --parity`.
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
    d.mkdir(exist_ok=True)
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
    assert cf.parity() == {"bots": [], "routines": []}
    p = _cli()
    assert p.returncode == 0, p.stdout + p.stderr
    assert p.stdout.splitlines() == ["bots: ok", "routines: ok"]


def test_a_backup_login_missing_a_gate_is_red(logins):
    # The measured 2026-11-30 shape: the backups hold one unrelated hook, no gates.
    _settings(logins / ".claude-bots", ["python3 hooks/new-view-gate.py"])
    gaps = cf.parity()
    assert gaps["bots"] == sorted(GATES)
    assert gaps["routines"] == []
    p = _cli()
    assert p.returncode == 1
    assert "bots: lacks 4 gate hook(s) of default" in p.stdout


def test_an_extra_hook_on_a_backup_is_not_drift(logins):
    # Parity is one-way: a backup may carry more gates, never fewer.
    _settings(logins / ".claude-routines", GATES + ["python3 hooks/extra.py"])
    assert cf.parity() == {"bots": [], "routines": []}


@pytest.mark.parametrize("which", [".claude", ".claude-bots"])
def test_an_unreadable_login_is_red_not_green(logins, which):
    (logins / which / "settings.json").write_text("{not json")
    gaps = cf.parity()
    assert None in gaps.values()
    assert _cli().returncode == 1


def test_the_output_names_logins_never_paths(logins):
    _settings(logins / ".claude-bots", [])
    out = _cli().stdout
    assert str(logins) not in out and "/" not in out


@pytest.mark.skipif(os.environ.get("KIPI_LIVE_LOGIN_PARITY") != "1",
                    reason="live logins are read only on request (KIPI_LIVE_LOGIN_PARITY=1)")
def test_live_backup_logins_carry_every_default_gate_hook(monkeypatch):
    monkeypatch.delenv("KIPI_CLAUDE_ACCOUNTS", raising=False)
    monkeypatch.delenv("KIPI_DEFAULT_CONFIG_DIR", raising=False)
    gaps = cf.parity()
    assert gaps, "no backup login listed in claude-accounts.json exists on this machine"
    bad = {k: ("unreadable" if v is None else len(v)) for k, v in gaps.items() if v is None or v}
    assert not bad, "backup login(s) lack default gate hooks: %s" % bad
