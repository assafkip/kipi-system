#!/usr/bin/env python3
"""Tests for secret-reach-inventory.py --launchd and its daily wiring (ASK-7564).

Every fixture lives under a pytest tmp_path: a fake HOME, a fake launchd
registry, fake plists and fake CLIs. No secret value, account id or full email
is ever allowed in the output.
"""

import datetime
import importlib.util
import json
import os
import pathlib
import plistlib
import shlex
import subprocess
import sys
from unittest import mock

SCRIPTS = pathlib.Path(__file__).resolve().parent
SCRIPT = SCRIPTS / "secret-reach-inventory.py"
HEALTH = SCRIPTS / "launchd-health-check.py"

FOUNDER_VALUE = "founder-linear-VALUE-7564"
SANA_VALUE = "sana-linear-VALUE-7564"
CODEX_ACCOUNT = "codex-account-id-VALUE-7564"


def write_plist(home, label, env=None):
    path = home / "Library" / "LaunchAgents" / f"{label}.plist"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps({
        "Label": label,
        "EnvironmentVariables": env or {},
    }))
    return path


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return path


def write_exe(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)
    return path


def run_launchd(tmp_path, home, registry, accounts=None):
    reg = write_json(tmp_path / "launchd-needs.json", registry)
    cmd = [sys.executable, str(SCRIPT), "--launchd", "--home", str(home),
           "--launchd-registry", str(reg)]
    if accounts is not None:
        cmd += ["--claude-accounts", str(accounts)]
    env = os.environ.copy()
    env["HOME"] = str(home)
    return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)


def claude_payload(logged_in=True, days=30, email="person@gmail.com"):
    expires = None
    if days is not None:
        expires = (datetime.datetime.now(datetime.timezone.utc)
                   + datetime.timedelta(days=days, hours=2)).isoformat()
        expires = expires.replace("+00:00", "Z")
    return {"loggedIn": logged_in, "email": email, "loginExpiresAt": expires}


def write_claude(tmp_path, home, default=None, explicit=None, other=None):
    default = default if default is not None else claude_payload()
    explicit = explicit if explicit is not None else claude_payload(
        logged_in=False, days=None)
    other = other if other is not None else claude_payload()
    paths = {}
    for name, payload in (("default", default), ("explicit", explicit),
                          ("other", other)):
        paths[name] = write_json(tmp_path / f"claude-{name}.json", payload)
    body = (
        "#!/bin/sh\n"
        'case "${CLAUDE_CONFIG_DIR:-}" in\n'
        f'  "") cat {shlex.quote(str(paths["default"]))} ;;\n'
        f'  */.claude) cat {shlex.quote(str(paths["explicit"]))} ;;\n'
        f'  *) cat {shlex.quote(str(paths["other"]))} ;;\n'
        "esac\n"
    )
    return write_exe(home / ".local" / "bin" / "claude", body)


def write_aws(home, status="AVAILABLE"):
    return write_exe(
        home / ".local" / "bin" / "aws",
        "#!/bin/sh\n"
        f"printf '%s\\n' '{{\"agreementAvailability\":{{\"status\":\"{status}\"}}}}'\n",
    )


def accounts_file(tmp_path, home, names=(".claude", ".claude-bots", ".claude-routines")):
    for name in names:
        (home / name).mkdir(parents=True, exist_ok=True)
        (home / name / ".claude.json").write_text("{}")
    return write_json(tmp_path / "claude-accounts.json",
                      {"accounts": [f"~/{name}" for name in names]})


def login_registry(accounts, orphan=False):
    return {"logins": {"accounts_file": str(accounts), "orphan_scan": orphan},
            "jobs": []}


def test_missing_file_is_red_before_green(tmp_path):
    home = tmp_path / "home"
    write_plist(home, "com.kipi.dispatch")
    registry = {"jobs": [{"label": "com.kipi.dispatch", "needs": [
        {"kind": "file", "path": "~/.config/kipi/needed-key"}]}]}
    red = run_launchd(tmp_path, home, registry)
    assert red.returncode == 1, red.stdout + red.stderr
    assert "[MISSING]" in red.stdout and "needed-key" in red.stdout
    key = home / ".config" / "kipi" / "needed-key"
    key.parent.mkdir(parents=True)
    key.write_text(SANA_VALUE)
    green = run_launchd(tmp_path, home, registry)
    assert green.returncode == 0, green.stdout + green.stderr
    assert "GREEN: 0 launchd need(s) red" in green.stdout
    assert SANA_VALUE not in green.stdout + green.stderr


def test_linear_founder_file_is_wrong_identity(tmp_path):
    home = tmp_path / "home"
    need = {"kind": "env", "name": "KIPI_LINEAR_API_KEY", "identity": "sana",
            "sana_file": "~/.config/kipi/linear-sana-token",
            "founder_file": "~/.config/kipi/linear-api-key"}
    registry = {"jobs": [{"label": "com.kipi.dispatch", "needs": [need]}]}
    founder = home / ".config" / "kipi" / "linear-api-key"
    founder.parent.mkdir(parents=True)
    founder.write_text(FOUNDER_VALUE)
    write_plist(home, "com.kipi.dispatch")
    red = run_launchd(tmp_path, home, registry)
    assert red.returncode == 1, red.stdout
    assert "WRONG-IDENTITY" in red.stdout and "founder" in red.stdout
    assert FOUNDER_VALUE not in red.stdout + red.stderr

    (home / ".config" / "kipi" / "linear-sana-token").write_text(SANA_VALUE)
    green = run_launchd(tmp_path, home, registry)
    assert green.returncode == 0, green.stdout
    assert "linear-identity-env.sh" in green.stdout
    assert SANA_VALUE not in green.stdout + green.stderr

    write_plist(home, "com.kipi.dispatch", {"KIPI_LINEAR_API_KEY": FOUNDER_VALUE})
    wrong = run_launchd(tmp_path, home, registry)
    assert wrong.returncode == 1
    assert "is the founder key" in wrong.stdout
    assert FOUNDER_VALUE not in wrong.stdout + wrong.stderr


def test_empty_sana_token_is_not_a_sana_identity(tmp_path):
    home = tmp_path / "home"
    need = {"kind": "env", "name": "KIPI_LINEAR_API_KEY", "identity": "sana",
            "sana_file": "~/.config/kipi/linear-sana-token",
            "founder_file": "~/.config/kipi/linear-api-key"}
    registry = {"jobs": [{"label": "com.kipi.dispatch", "needs": [need]}]}
    founder = home / ".config" / "kipi" / "linear-api-key"
    founder.parent.mkdir(parents=True)
    founder.write_text(FOUNDER_VALUE)
    sana = home / ".config" / "kipi" / "linear-sana-token"
    sana.write_text("  \n")
    write_plist(home, "com.kipi.dispatch")

    red = run_launchd(tmp_path, home, registry)
    assert red.returncode == 1, red.stdout
    assert "WRONG-IDENTITY" in red.stdout and "founder" in red.stdout
    assert FOUNDER_VALUE not in red.stdout + red.stderr

    founder.unlink()
    missing = run_launchd(tmp_path, home, registry)
    assert missing.returncode == 1, missing.stdout
    assert "[MISSING] com.kipi.dispatch:env:KIPI_LINEAR_API_KEY" in missing.stdout
    assert "linear-sana-token" in missing.stdout
    assert SANA_VALUE not in missing.stdout + missing.stderr

    sana.write_text(SANA_VALUE)
    green = run_launchd(tmp_path, home, registry)
    assert green.returncode == 0, green.stdout
    assert SANA_VALUE not in green.stdout + green.stderr


def test_duplicate_codex_account_is_red_then_distinct_green(tmp_path):
    home = tmp_path / "home"
    write_plist(home, "com.kipi.dispatch")
    for name in (".codex", ".codex-alt"):
        write_json(home / name / "auth.json",
                   {"tokens": {"account_id": CODEX_ACCOUNT}})
    registry = {"jobs": [{"label": "com.kipi.dispatch", "needs": [
        {"kind": "codex_home", "path": "~/.codex", "account_group": "codex"},
        {"kind": "codex_home", "path": "~/.codex-alt", "account_group": "codex"}]}]}
    red = run_launchd(tmp_path, home, registry)
    assert red.returncode == 1, red.stdout
    assert red.stdout.count("duplicate codex account") == 2, red.stdout
    assert "~/.codex" in red.stdout and "~/.codex-alt" in red.stdout
    assert CODEX_ACCOUNT not in red.stdout + red.stderr

    write_json(home / ".codex-alt" / "auth.json",
               {"tokens": {"account_id": "another-account-id"}})
    green = run_launchd(tmp_path, home, registry)
    assert green.returncode == 0, green.stdout
    assert "another-account-id" not in green.stdout + green.stderr


def test_bedrock_use_case_form_is_red_then_available_green(tmp_path):
    home = tmp_path / "home"
    write_plist(home, "com.kipi.dispatch")
    registry = {"jobs": [{"label": "com.kipi.dispatch", "needs": [
        {"kind": "aws_profile", "profile": "ktlyst", "region": "us-east-1",
         "model": "anthropic.claude-opus-5"}]}]}
    write_aws(home, "NOT_AVAILABLE")
    red = run_launchd(tmp_path, home, registry)
    assert red.returncode == 1, red.stdout
    assert "use-case form" in red.stdout and "NOT_AVAILABLE" in red.stdout

    write_aws(home, "AVAILABLE")
    green = run_launchd(tmp_path, home, registry)
    assert green.returncode == 0, green.stdout
    assert "available" in green.stdout


def test_default_expiry_is_red_and_explicit_spelling_is_a_finding(tmp_path):
    home = tmp_path / "home"
    accounts = accounts_file(tmp_path, home)
    registry = login_registry(accounts)
    write_claude(tmp_path, home,
                 default=claude_payload(days=3),
                 explicit=claude_payload(logged_in=False, days=None),
                 other=claude_payload(days=30))
    red = run_launchd(tmp_path, home, registry, accounts)
    assert red.returncode == 1, red.stdout
    assert "[MISSING] login:default " in red.stdout
    assert "[FINDING] login:default-explicit " in red.stdout
    assert "[MISSING] login:default-explicit" not in red.stdout
    assert "expires in 3d" in red.stdout
    assert "logged out" in red.stdout
    assert "person@gmail.com" not in red.stdout + red.stderr

    write_claude(tmp_path, home,
                 default=claude_payload(days=30),
                 explicit=claude_payload(logged_in=False, days=None),
                 other=claude_payload(days=30))
    green = run_launchd(tmp_path, home, registry, accounts)
    assert green.returncode == 0, green.stdout
    assert "[OK] login:default " in green.stdout
    assert "[FINDING] login:default-explicit " in green.stdout
    assert "[MISSING]" not in green.stdout
    assert "logged out" in green.stdout
    assert "gmail.com" in green.stdout
    assert "person@gmail.com" not in green.stdout + green.stderr


def test_failover_limit_stays_separate_from_logged_out(tmp_path):
    home = tmp_path / "home"
    accounts = accounts_file(tmp_path, home, names=(".claude",))
    registry = login_registry(accounts)
    write_claude(tmp_path, home, default=claude_payload(days=30),
                 explicit=claude_payload(days=30))
    log = home / ".config" / "kipi" / "claude-failover.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"account": "default", "at": "2026-12-20T00:00:00Z",
                               "caller": "test", "rc": 1, "out": ["default"]}) + "\n")
    limited = run_launchd(tmp_path, home, registry, accounts)
    assert limited.returncode == 0, limited.stdout
    assert "last-failover limit" in limited.stdout
    assert "logged out" not in limited.stdout

    write_claude(tmp_path, home, default=claude_payload(logged_in=False, days=None),
                 explicit=claude_payload(logged_in=False, days=None))
    logged_out = run_launchd(tmp_path, home, registry, accounts)
    assert logged_out.returncode == 1
    assert "logged out" in logged_out.stdout
    assert "last-failover limit" in logged_out.stdout


def test_fallback_row_reports_the_exhausted_login_too(tmp_path):
    home = tmp_path / "home"
    accounts = accounts_file(tmp_path, home, names=(".claude", ".claude-bots"))
    write_claude(tmp_path, home)
    log = home / ".config" / "kipi" / "claude-failover.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({
        "account": "bots", "at": "2026-12-20T00:00:00Z", "caller": "test",
        "rc": 0, "out": ["default"], "failover": "answered"}) + "\n")
    proc = run_launchd(tmp_path, home, login_registry(accounts), accounts)
    assert proc.returncode == 0, proc.stdout
    default = next(line for line in proc.stdout.splitlines()
                   if "login:default " in line)
    bots = next(line for line in proc.stdout.splitlines()
                if "login:bots " in line)
    assert "last-failover limit" in default, default
    assert "last-failover ok" in bots, bots


def test_orphan_claude_login_dir_is_reported(tmp_path):
    home = tmp_path / "home"
    accounts = accounts_file(tmp_path, home, names=(".claude",))
    orphan = home / ".claude-cron"
    orphan.mkdir()
    (orphan / ".claude.json").write_text("{}")
    write_claude(tmp_path, home)
    red = run_launchd(tmp_path, home, login_registry(accounts, orphan=True), accounts)
    assert red.returncode == 1, red.stdout
    assert "login:orphan:.claude-cron" in red.stdout
    assert "no consumer" in red.stdout


def test_launchd_values_are_never_printed(tmp_path):
    home = tmp_path / "home"
    write_plist(home, "com.kipi.dispatch", {"KIPI_LINEAR_API_KEY": FOUNDER_VALUE})
    founder = home / ".config" / "kipi" / "linear-api-key"
    founder.parent.mkdir(parents=True)
    founder.write_text(FOUNDER_VALUE)
    registry = {"jobs": [{"label": "com.kipi.dispatch", "needs": [
        {"kind": "env", "name": "KIPI_LINEAR_API_KEY", "identity": "sana",
         "sana_file": "~/.config/kipi/linear-sana-token",
         "founder_file": "~/.config/kipi/linear-api-key"}]}]}
    proc = run_launchd(tmp_path, home, registry)
    assert proc.returncode == 1
    assert FOUNDER_VALUE not in proc.stdout + proc.stderr


def load_health():
    spec = importlib.util.spec_from_file_location("launchd_health_7564", HEALTH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_credential_keys_reads_only_red_rows():
    wd = load_health()
    out = ("  [OK] job:x  fine\n"
           "  [MISSING] a:b:c  file absent\n"
           "  [WRONG-IDENTITY] d:e:f  duplicate\n"
           "  RED: 2 launchd need(s) red\n")
    assert wd.credential_keys(out) == ["a:b:c", "d:e:f"]


def test_inventory_exit_1_without_red_rows_alerts_error_not_recovery(tmp_path):
    wd = load_health()
    home = tmp_path / "home"
    assert wd.credential_alert(home, ["known:red"], lambda message: True) == (
        "credential alert sent")
    crashed = write_exe(
        tmp_path / "crashed-inventory.py",
        "#!/usr/bin/env python3\nraise RuntimeError('inventory crashed')\n",
    )
    sent = []
    keys = wd.run_credential_check(
        home, script=crashed, notify=lambda message: sent.append(message) or True)
    assert keys == ["launchd-check:error"]
    assert len(sent) == 1
    assert "launchd-check:error" in sent[0]
    state = json.loads((home / wd.CREDENTIAL_STATE).read_text())
    assert state == {"red": ["launchd-check:error"]}


def test_inventory_timeout_and_launch_failure_alert_error(tmp_path):
    wd = load_health()
    failures = (
        ("timeout", subprocess.TimeoutExpired(cmd="inventory", timeout=300)),
        ("launch", OSError("cannot launch inventory")),
    )
    for name, failure in failures:
        home = tmp_path / name
        sent = []
        with mock.patch.object(wd.subprocess, "run", side_effect=failure):
            keys = wd.run_credential_check(
                home, script=tmp_path / "inventory.py",
                notify=lambda message: sent.append(message) or True)
        assert keys == ["launchd-check:error"]
        assert len(sent) == 1
        assert "launchd-check:error" in sent[0]
        state = json.loads((home / wd.CREDENTIAL_STATE).read_text())
        assert state == {"red": ["launchd-check:error"]}


def test_run_credential_check_reads_the_real_inventory(tmp_path):
    wd = load_health()
    home = tmp_path / "home"
    write_plist(home, "com.kipi.dispatch")
    registry = write_json(tmp_path / "launchd-needs.json", {"jobs": [
        {"label": "com.kipi.dispatch", "needs": [
            {"kind": "file", "path": "~/.config/kipi/needed-key"}]}]})
    keys = wd.run_credential_check(home, dry_run=True, script=SCRIPT,
                                   registry=registry)
    assert keys == ["com.kipi.dispatch:file:~/.config/kipi/needed-key"]
    wd = load_health()
    home = tmp_path / "home"
    sent = []

    def notify(message):
        sent.append(message)
        return True

    assert wd.credential_alert(home, ["b", "a"], notify) == "credential alert sent"
    assert wd.credential_alert(home, ["a", "b"], notify) == ""
    assert len(sent) == 1
    assert "a, b" in sent[0] and "2 red need" in sent[0]

    assert wd.credential_alert(home, ["b", "c"], notify) == "credential alert sent"
    assert len(sent) == 2
    assert wd.credential_alert(home, [], notify) == "credentials recovered; state recorded"
    assert wd.credential_alert(home, [], notify) == ""
    assert len(sent) == 2


def test_credential_alert_failure_keeps_state_for_retry(tmp_path):
    wd = load_health()
    home = tmp_path / "home"
    assert wd.credential_alert(home, ["a"], lambda message: False) == (
        "credential alert not sent; retried next run")
    sent = []
    assert wd.credential_alert(home, ["a"], lambda message: sent.append(message) or True) == (
        "credential alert sent")
    assert len(sent) == 1


def test_launchd_health_plist_wires_the_credential_check():
    plist = SCRIPTS / "com.kipi.launchd-health.plist"
    args = plistlib.loads(plist.read_bytes())["ProgramArguments"]
    assert "--launchd-credentials" in args


def test_explicit_spelling_finding_does_not_reach_alert(tmp_path, capsys):
    home = tmp_path / "home"
    accounts = accounts_file(tmp_path, home)
    write_claude(tmp_path, home,
                 default=claude_payload(days=30),
                 explicit=claude_payload(logged_in=False, days=None),
                 other=claude_payload(days=30))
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