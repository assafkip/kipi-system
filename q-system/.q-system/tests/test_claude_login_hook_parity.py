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


# ------------------------------------------------------------------ ASK-6125 ----
# The only sanctioned way to close a parity gap: apply_claude_changes.py --mirror-logins.
# Before it existed apply-claude-changes.sh refused every backup-login path at
# scoped_path ("edit path is outside .claude/"), so --parity stayed red with no fix.
ENGINE = SCRIPTS / "apply_claude_changes.py"


def _mirror(root, *extra):
    env = dict(os.environ, KIPI_NOTIFY="/usr/bin/true")
    return subprocess.run([sys.executable, str(ENGINE), "--mirror-logins", "--root", str(root)]
                          + list(extra), capture_output=True, text=True, env=env,
                          stdin=subprocess.DEVNULL)


@pytest.fixture
def gap(logins):
    # The ticket's shape: a default login with 4 gates, a backup with 1.
    _settings(logins / ".claude-bots", GATES[:1], {"theme": "dark"})
    (logins / "repo").mkdir()
    return logins


def _hooks_of(d):
    return json.loads((d / "settings.json").read_text())


def test_mirror_brings_a_backup_to_parity(gap):
    assert "bots lacks 3 gate hook(s) of default" in cf.parity()
    p = _mirror(gap / "repo")
    assert p.returncode == 0, p.stdout + p.stderr
    assert p.stdout.startswith("OK mirrored"), p.stdout
    assert "bots +3" in p.stdout
    assert cf.parity() == []
    # Additive only: the backup's own keys survive.
    assert _hooks_of(gap / ".claude-bots")["theme"] == "dark"


def test_mirror_is_idempotent(gap):
    assert _mirror(gap / "repo").returncode == 0
    before = (gap / ".claude-bots" / "settings.json").read_text()
    p = _mirror(gap / "repo")
    assert p.returncode == 0 and "already-applied" in p.stdout, p.stdout
    assert (gap / ".claude-bots" / "settings.json").read_text() == before


def test_mirror_never_removes_or_copies_a_backup_only_hook(gap):
    _settings(gap / ".claude-routines", GATES + ["python3 hooks/extra.py"])
    p = _mirror(gap / "repo")
    assert p.returncode == 0, p.stdout
    routines = cf._hooks(str(gap / ".claude-routines"))
    assert "python3 hooks/extra.py" in routines          # never removed
    assert "python3 hooks/extra.py" not in cf._hooks(str(gap / ".claude-bots"))  # never spread
    assert "python3 hooks/extra.py" not in cf._hooks(str(gap / ".claude"))       # default untouched
    # The gap left is the backup-only hook, and the line says so instead of "ok".
    assert "default lacks 1 gate hook(s) of routines" in cf.parity()
    assert "gap(s) remain" in p.stdout


def test_mirror_writes_only_dirs_in_the_accounts_list(gap):
    stray = Path(_settings(gap / ".claude-stray", GATES[:1]))
    _mirror(gap / "repo")
    assert cf._hooks(str(stray)) == {GATES[0]}


def test_mirror_keeps_event_and_matcher(gap):
    d = gap / ".claude"
    body = _hooks_of(d)
    body["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "bash hooks/stop.sh",
                                          "timeout": 7}]}]
    (d / "settings.json").write_text(json.dumps(body))
    assert _mirror(gap / "repo").returncode == 0
    bots = _hooks_of(gap / ".claude-bots")["hooks"]
    assert bots["Stop"] == [{"hooks": [{"type": "command", "command": "bash hooks/stop.sh",
                                        "timeout": 7}]}]
    pre = bots["PreToolUse"]
    assert len(pre) == 1 and pre[0]["matcher"] == "*"
    assert [h["command"] for h in pre[0]["hooks"]] == GATES


def test_mirror_refuses_an_unreadable_backup_and_writes_nothing(gap):
    (gap / ".claude-routines" / "settings.json").write_text("{not json")
    before = (gap / ".claude-bots" / "settings.json").read_text()
    p = _mirror(gap / "repo")
    assert p.returncode == 2 and "REFUSED" in p.stdout and "routines" in p.stdout, p.stdout
    assert (gap / ".claude-bots" / "settings.json").read_text() == before  # all or nothing


def test_mirror_refuses_an_unreadable_default(gap):
    (gap / ".claude" / "settings.json").write_text("[]")
    before = (gap / ".claude-bots" / "settings.json").read_text()
    p = _mirror(gap / "repo")
    assert p.returncode == 2 and "default" in p.stdout, p.stdout
    assert (gap / ".claude-bots" / "settings.json").read_text() == before


def test_mirror_reverts_when_the_written_file_fails_the_ratchet(gap, monkeypatch, capsys):
    # Negative self-test of the L3 step: a write that lands torn must be restored.
    import importlib.util
    spec = importlib.util.spec_from_file_location("acc_mirror", str(ENGINE))
    eng = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(eng)
    before = (gap / ".claude-bots" / "settings.json").read_text()
    real = eng._write_atomic

    def torn(path, text):
        real(path, text.replace(GATES[0], "bash hooks/gutted.sh"))
    monkeypatch.setattr(eng, "_write_atomic", torn)
    assert eng.main(["--mirror-logins", "--root", str(gap / "repo")]) == 3
    assert "REVERTED" in capsys.readouterr().out
    assert (gap / ".claude-bots" / "settings.json").read_text() == before


def test_mirror_output_names_logins_never_paths(gap):
    out = _mirror(gap / "repo").stdout.split(" (log:")[0]
    assert out and str(gap) not in out


def _add_group(d, event, group):
    body = _hooks_of(d)
    body["hooks"].setdefault(event, []).append(group)
    (d / "settings.json").write_text(json.dumps(body))


def test_mirror_handles_a_piped_matcher(gap):
    # PR #1183 round 1: "Edit|Write" split as event|matcher|command made the ratchet
    # demand the pseudo-command "Write|..." and refuse the real logins.
    _add_group(gap / ".claude", "PreToolUse",
               {"matcher": "Edit|Write", "hooks": [{"type": "command", "command": "python3 hooks/w.py"}]})
    # The backup already runs the command under another matcher, so a split that
    # reads "Write|python3 hooks/w.py" as the command finds it nowhere.
    _add_group(gap / ".claude-bots", "PreToolUse",
               {"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 hooks/w.py"}]})
    p = _mirror(gap / "repo")
    assert p.returncode == 0, p.stdout
    groups = _hooks_of(gap / ".claude-bots")["hooks"]["PreToolUse"]
    assert {"matcher": "Edit|Write",
            "hooks": [{"type": "command", "command": "python3 hooks/w.py"}]} in groups


def test_mirror_wires_a_gate_on_every_event_the_default_does(gap):
    # PR #1183 round 1: deduping by command put a gate the default runs on two
    # events onto one, while command-only parity read ok.
    _add_group(gap / ".claude", "PostToolUse",
               {"matcher": "*", "hooks": [{"type": "command", "command": GATES[0]}]})
    assert _mirror(gap / "repo").returncode == 0
    hooks = _hooks_of(gap / ".claude-bots")["hooks"]
    assert GATES[0] in [h["command"] for g in hooks["PostToolUse"] for h in g["hooks"]]
    assert GATES[0] in [h["command"] for g in hooks["PreToolUse"] for h in g["hooks"]]


def test_mirror_reverts_a_write_that_lands_a_gate_on_fewer_events(gap, monkeypatch, capsys):
    # The post-write ratchet must count (event, matcher, command), not commands:
    # a landed file that lost the PostToolUse copy still names the command once.
    import importlib.util
    _add_group(gap / ".claude", "PostToolUse",
               {"matcher": "*", "hooks": [{"type": "command", "command": GATES[0]}]})
    spec = importlib.util.spec_from_file_location("acc_mirror2", str(ENGINE))
    eng = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(eng)
    before = (gap / ".claude-bots" / "settings.json").read_text()
    real = eng._write_atomic

    def torn(path, text):
        body = json.loads(text)
        body["hooks"].pop("PostToolUse", None)
        real(path, json.dumps(body))
    monkeypatch.setattr(eng, "_write_atomic", torn)
    assert eng.main(["--mirror-logins", "--root", str(gap / "repo")]) == 3
    assert "REVERTED" in capsys.readouterr().out
    assert (gap / ".claude-bots" / "settings.json").read_text() == before


# --------------------------------------------------- gates a plugin carries ----
# ASK-6125 follow-on, 2026-12-15: after --mirror-logins, --parity still read "default
# lacks 1 gate hook(s) of bots". The backups wire new-view-gate.py explicitly in
# settings.json; the default runs it through an enabled plugin's hooks.json, which
# _hooks never read. These fixtures name no machine path: the plugin tree is built
# under tmp_path in the same layout (marketplace clone, versioned install cache).

PLUGIN = "kipi-core@kipi"
PLUGIN_HOOK = 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/new-view-gate.py"'


def _explicit(home):
    gate = "%s/.claude/plugins/marketplaces/kipi/plugins/kipi-core/hooks/new-view-gate.py" % home
    return "test ! -f %s || python3 %s" % (gate, gate)


def _install(config_dir, hooks_json, enabled=True):
    """A login whose user layer enables PLUGIN, installed in its own plugin registry."""
    root = config_dir / "plugins" / "cache" / "kipi" / "kipi-core" / "1.0.0"
    (root / "hooks").mkdir(parents=True)
    if hooks_json is not None:
        (root / "hooks" / "hooks.json").write_text(hooks_json)
    (config_dir / "plugins" / "installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {PLUGIN: [{"scope": "user", "installPath": str(root)}]}}))
    _settings(config_dir, GATES, {"enabledPlugins": {PLUGIN: enabled}})


def _plugin_gap(logins, hooks_json, enabled=True):
    _install(logins / ".claude", hooks_json, enabled)
    for b in (".claude-bots", ".claude-routines"):
        _settings(logins / b, GATES + [_explicit(logins)])
    return cf.parity()


HOOKS_JSON = json.dumps({"hooks": {"PreToolUse": [
    {"matcher": "Write|Edit", "hooks": [{"type": "command", "command": PLUGIN_HOOK}]}]}})


def test_a_gate_the_default_runs_through_an_enabled_plugin_is_no_gap(logins):
    assert _plugin_gap(logins, HOOKS_JSON) == []
    # Same gate both sides, one id: the cache path and the clone path both drop out.
    assert cf._hooks(str(logins / ".claude")) == cf._hooks(str(logins / ".claude-bots"))


def test_a_disabled_plugin_still_leaves_the_gap(logins):
    assert _plugin_gap(logins, HOOKS_JSON, enabled=False) == [
        "default lacks 1 gate hook(s) of bots", "default lacks 1 gate hook(s) of routines"]


def test_a_plugin_installed_but_not_enabled_leaves_the_gap(logins):
    _plugin_gap(logins, HOOKS_JSON)
    _settings(logins / ".claude", GATES)       # enabledPlugins gone, install left behind
    assert "default lacks 1 gate hook(s) of bots" in cf.parity()


@pytest.mark.parametrize("hooks_json", ["{not json", "[]", '{"hooks": "x"}'])
def test_an_unreadable_plugin_hooks_file_never_counts_as_present(logins, hooks_json):
    assert _plugin_gap(logins, hooks_json) == ["default: enabled plugin hooks unreadable"]
    why = cf.may_switch(["claude", "-p", "x"], str(logins / ".claude-bots"),
                        str(logins / ".claude"))
    assert why == "cannot read default enabled plugin hooks, so its gate hooks are unknown"


def test_an_enabled_plugin_with_no_install_record_is_unknown(logins):
    _plugin_gap(logins, HOOKS_JSON)
    (logins / ".claude" / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {}}))
    assert cf._hooks(str(logins / ".claude")) is None


def test_a_plugin_hook_the_backup_lacks_is_a_gap(logins):
    # The other direction: the plugin gate counts on the default, so a backup that does
    # not wire it is short, which the settings-only read could never see.
    _install(logins / ".claude", HOOKS_JSON)
    assert cf.parity() == ["bots lacks 1 gate hook(s) of default",
                           "routines lacks 1 gate hook(s) of default"]
