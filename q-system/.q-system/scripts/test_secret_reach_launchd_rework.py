#!/usr/bin/env python3
"""ASK-7564 rework tests: the default-explicit spelling stays informational."""

import datetime
import importlib.util
import json
import pathlib
import shlex

SCRIPTS = pathlib.Path(__file__).resolve().parent
SCRIPT = SCRIPTS / "secret-reach-inventory.py"
HEALTH = SCRIPTS / "launchd-health-check.py"


def load_health():
    spec = importlib.util.spec_from_file_location("launchd_health_7564_rework", HEALTH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return path


def write_exe(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)
    return path


def payload(logged_in, days):
    expires = None
    if days is not None:
        expires = (datetime.datetime.now(datetime.timezone.utc)
                   + datetime.timedelta(days=days, hours=2)).isoformat()
        expires = expires.replace("+00:00", "Z")
    return {"loggedIn": logged_in, "email": "person@gmail.com",
            "loginExpiresAt": expires}


def write_claude(tmp_path, home):
    paths = {
        "default": write_json(tmp_path / "claude-default.json", payload(True, 30)),
        "explicit": write_json(tmp_path / "claude-explicit.json",
                               payload(False, None)),
        "other": write_json(tmp_path / "claude-other.json", payload(True, 30)),
    }
    body = (
        "#!/bin/sh\n"
        'case "${CLAUDE_CONFIG_DIR:-}" in\n'
        f'  "") cat {shlex.quote(str(paths["default"]))} ;;\n'
        f'  */.claude) cat {shlex.quote(str(paths["explicit"]))} ;;\n'
        f'  *) cat {shlex.quote(str(paths["other"]))} ;;\n'
        "esac\n"
    )
    return write_exe(home / ".local" / "bin" / "claude", body)


def test_explicit_spelling_finding_does_not_reach_alert(tmp_path, capsys):
    home = tmp_path / "home"
    for name in (".claude", ".claude-bots", ".claude-routines"):
        (home / name).mkdir(parents=True, exist_ok=True)
        (home / name / ".claude.json").write_text("{}")
    accounts = write_json(tmp_path / "claude-accounts.json", {"accounts": [
        "~/.claude", "~/.claude-bots", "~/.claude-routines"]})
    write_claude(tmp_path, home)
    registry = write_json(tmp_path / "launchd-needs.json", {
        "logins": {"accounts_file": str(accounts), "orphan_scan": False},
        "jobs": [],
    })
    wd = load_health()
    keys = wd.run_credential_check(home, dry_run=True, script=SCRIPT,
                                   registry=registry)
    out = capsys.readouterr().out
    assert keys == []
    assert "[FINDING] login:default-explicit" in out


def test_credential_keys_ignores_finding_rows():
    wd = load_health()
    out = ("  [MISSING] real:red  file absent\n"
           "  [FINDING] login:default-explicit  logged out\n"
           "  RED: 1 launchd need(s) red\n")
    assert wd.credential_keys(out) == ["real:red"]


def test_live_credential_flag_is_documented_not_refused():
    wd = load_health()
    assert "--launchd-credentials" in wd.__doc__
    assert "Any flag that is not a dry alias is REFUSED" not in wd.__doc__


def test_refusal_message_names_the_live_credential_flag(capsys):
    wd = load_health()
    assert wd.main(["--bogus"]) == 0
    assert "--launchd-credentials" in capsys.readouterr().err