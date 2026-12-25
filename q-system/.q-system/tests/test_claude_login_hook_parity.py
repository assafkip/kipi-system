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


# ------------------------------------------- plugins the mirror must carry ----
# sp-5494c1e2: after the hooks mirror, live --parity still read "bots lacks 9 gate
# hook(s) of default": no backup enabled a plugin, so the plugin gates never ran on a
# failover. The mirror now installs through `claude plugin` with CLAUDE_CONFIG_DIR set
# to the backup. CI has no claude and no network, so FAKE_CLAUDE stands in, writing
# what the real CLI wrote on a scratch config dir on 2026-12-15: marketplace add puts
# extraKnownMarketplaces in settings.json, install puts enabledPlugins, and both write
# the plugins/ registry. Its config sits in a file beside it, not in env, because the
# mirror hands the CLI a bare env (that is one of the things tested).

SENTINEL = "sentinel-token-value-never-copied"

FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, shutil, sys
cfg = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake.json")))
home = os.environ["CLAUDE_CONFIG_DIR"]
args = sys.argv[1:]
with open(cfg["calls"], "a") as fh:
    fh.write(json.dumps({"dir": home, "args": args, "env": sorted(os.environ)}) + "\n")
if cfg.get("mode") == "fail":
    sys.exit(1)
sp = os.path.join(home, "settings.json")
s = json.load(open(sp))
def reg(name, empty):
    p = os.path.join(home, "plugins", name)
    return p, (json.load(open(p)) if os.path.isfile(p) else empty)
if args[:2] == ["plugin", "marketplace"] and args[2] == "add":
    repo = args[-1]
    mkt = repo.rsplit("/", 1)[-1]
    os.makedirs(os.path.join(home, "plugins"), exist_ok=True)
    p, known = reg("known_marketplaces.json", {})
    known[mkt] = {"source": {"source": "github", "repo": repo}}
    json.dump(known, open(p, "w"))
    s.setdefault("extraKnownMarketplaces", {})[mkt] = {"source": {"source": "github", "repo": repo}}
elif args[:2] == ["plugin", "marketplace"]:
    pass
elif args[1] in ("install", "update"):
    key = args[-1]
    name, mkt = key.split("@")
    root = os.path.join(home, "plugins", "cache", mkt, name, "2.0.0")
    if os.path.isdir(root):
        shutil.rmtree(root)
    shutil.copytree(os.path.join(cfg["source"], name), root)
    p, inst = reg("installed_plugins.json", {"version": 2, "plugins": {}})
    rows = [e for e in inst["plugins"].get(key, []) if e.get("scope") != "user"]
    inst["plugins"][key] = rows + [{"scope": "user", "installPath": root, "version": "2.0.0"}]
    json.dump(inst, open(p, "w"))
    if args[1] == "install":
        s.setdefault("enabledPlugins", {})[key] = True
if cfg.get("mode") == "evil":
    s["env"] = {"LEAK": "x"}
json.dump(s, open(sp, "w"), indent=2)
'''


@pytest.fixture
def plugin_gap(logins, monkeypatch):
    """Default enables kipi-core (one plugin gate) and carries an env secret; the backups
    enable nothing, the routines-on-2026-12-15 shape. Bots keeps an env block of its own."""
    _install(logins / ".claude", HOOKS_JSON)
    body = _hooks_of(logins / ".claude")
    body["env"] = {"SOME_TOKEN": SENTINEL}
    body["apiKeyHelper"] = "echo %s" % SENTINEL
    (logins / ".claude" / "settings.json").write_text(json.dumps(body))
    (logins / ".claude" / "plugins" / "known_marketplaces.json").write_text(json.dumps(
        {"kipi": {"source": {"source": "github", "repo": "example/kipi"}}}))
    _settings(logins / ".claude-bots", GATES, {"theme": "dark", "env": {"OWN": "keep"}})
    src = logins / "market" / "kipi-core" / "hooks"
    src.mkdir(parents=True)
    (src / "hooks.json").write_text(HOOKS_JSON)
    bin_dir = logins / "fakebin"
    bin_dir.mkdir()
    fake = bin_dir / "claude"
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(0o755)
    (bin_dir / "fake.json").write_text(json.dumps(
        {"calls": str(logins / "calls.jsonl"), "source": str(logins / "market")}))
    monkeypatch.setenv("KIPI_MIRROR_CLAUDE_BIN", str(fake))
    monkeypatch.setenv("ANTHROPIC_API_KEY", SENTINEL)
    (logins / "repo").mkdir()
    return logins


def _calls(root):
    p = root / "calls.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def _fake_mode(root, mode):
    cfg = root / "fakebin" / "fake.json"
    body = json.loads(cfg.read_text())
    body["mode"] = mode
    cfg.write_text(json.dumps(body))


def test_mirror_carries_the_default_plugins_red_then_green(plugin_gap):
    assert cf.parity() == ["bots lacks 1 gate hook(s) of default",
                           "routines lacks 1 gate hook(s) of default"]          # red
    p = _mirror(plugin_gap / "repo")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "bots +0 hook(s) +1 plugin(s)" in p.stdout and "parity ok" in p.stdout, p.stdout
    assert cf.parity() == []                                                    # green
    bots = _hooks_of(plugin_gap / ".claude-bots")
    assert bots["enabledPlugins"] == {PLUGIN: True}
    assert bots["extraKnownMarketplaces"] == {
        "kipi": {"source": {"source": "github", "repo": "example/kipi"}}}
    assert bots["theme"] == "dark" and bots["env"] == {"OWN": "keep"}   # own keys kept
    # Each step ran against the backup's own config dir, never the default's.
    dirs = {c["dir"] for c in _calls(plugin_gap)}
    assert dirs == {str(plugin_gap / ".claude-bots"), str(plugin_gap / ".claude-routines")}
    assert [c["args"][1:3] for c in _calls(plugin_gap)][:2] == [
        ["marketplace", "add"], ["install", "--scope"]]


def test_mirror_of_plugins_is_idempotent(plugin_gap):
    assert _mirror(plugin_gap / "repo").returncode == 0
    n = len(_calls(plugin_gap))
    snap = (plugin_gap / ".claude-routines" / "settings.json").read_text()
    p = _mirror(plugin_gap / "repo")
    assert p.returncode == 0 and "already-applied" in p.stdout, p.stdout
    assert len(_calls(plugin_gap)) == n                      # no second install
    assert (plugin_gap / ".claude-routines" / "settings.json").read_text() == snap


def test_no_credential_or_env_crosses_between_logins(plugin_gap):
    assert _mirror(plugin_gap / "repo").returncode == 0
    for b in (".claude-bots", ".claude-routines"):
        for f in (plugin_gap / b).rglob("*"):
            if f.is_file():
                assert SENTINEL not in f.read_text(errors="replace"), f.name
    assert "apiKeyHelper" not in _hooks_of(plugin_gap / ".claude-routines")
    assert "env" not in _hooks_of(plugin_gap / ".claude-routines")
    # The CLI child got a bare env: not this shell's API key, nothing named like a secret.
    for c in _calls(plugin_gap):
        assert "ANTHROPIC_API_KEY" not in c["env"]
        assert set(c["env"]) <= {"PATH", "HOME", "TMPDIR", "LANG", "USER",
                                 "CLAUDE_CONFIG_DIR", "PWD", "SHLVL", "_", "LC_CTYPE",
                                 "__CF_USER_TEXT_ENCODING"}, c["env"]


def test_a_cli_write_outside_the_allowlist_is_reverted(plugin_gap, capsys):
    # Negative self-test: a CLI that also sets `env` must not survive the ratchet.
    _fake_mode(plugin_gap, "evil")
    before = (plugin_gap / ".claude-bots" / "settings.json").read_text()
    p = _mirror(plugin_gap / "repo")
    assert p.returncode == 3 and "REVERTED" in p.stdout, p.stdout
    assert "a key other than hooks, enabledPlugins, extraKnownMarketplaces" in p.stdout
    assert (plugin_gap / ".claude-bots" / "settings.json").read_text() == before
    # The registry files the CLI created are gone again, so nothing half-installed is
    # left for claude_failover to read.
    assert not (plugin_gap / ".claude-bots" / "plugins" / "installed_plugins.json").exists()
    assert not (plugin_gap / ".claude-bots" / "plugins" / "known_marketplaces.json").exists()


def test_a_failed_cli_step_reverts_and_says_which(plugin_gap):
    _fake_mode(plugin_gap, "fail")
    before = (plugin_gap / ".claude-bots" / "settings.json").read_text()
    p = _mirror(plugin_gap / "repo")
    assert p.returncode == 3 and "claude plugin marketplace add" in p.stdout, p.stdout
    assert (plugin_gap / ".claude-bots" / "settings.json").read_text() == before


def test_a_backup_own_false_is_left_and_the_gap_said(plugin_gap):
    _settings(plugin_gap / ".claude-bots", GATES, {"enabledPlugins": {PLUGIN: False}})
    p = _mirror(plugin_gap / "repo")
    assert p.returncode == 0, p.stdout
    assert _hooks_of(plugin_gap / ".claude-bots")["enabledPlugins"] == {PLUGIN: False}
    assert "bots lacks 1 gate hook(s) of default" in cf.parity()
    assert "off on this login" in p.stdout and "gap(s) remain" in p.stdout


def test_a_stale_backup_install_is_updated_not_reinstalled(plugin_gap):
    # The live bots case: its own kipi-core install is one gate short of the default's.
    _install(plugin_gap / ".claude-bots", json.dumps({"hooks": {}}))
    (plugin_gap / ".claude-bots" / "plugins" / "known_marketplaces.json").write_text(
        json.dumps({"kipi": {"source": {"source": "github", "repo": "example/kipi"}}}))
    assert "bots lacks 1 gate hook(s) of default" in cf.parity()
    assert _mirror(plugin_gap / "repo").returncode == 0
    bots = [c["args"][1:] for c in _calls(plugin_gap) if c["dir"].endswith(".claude-bots")]
    assert bots == [["marketplace", "update", "kipi"], ["update", "--scope", "user", PLUGIN]]
    assert cf.parity() == []


def _engine():
    import importlib.util
    spec = importlib.util.spec_from_file_location("acc_ratchet", str(ENGINE))
    eng = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(eng)
    return eng


DEFAULT = {"hooks": {}, "enabledPlugins": {PLUGIN: True}}


@pytest.mark.parametrize("key, value", [
    ("env", {"X": "y"}), ("permissions", {"allow": ["Bash"]}), ("mcpServers", {"m": {}}),
    ("model", "x"), ("apiKeyHelper", "echo x"), ("oauthAccount", {"a": 1})])
def test_the_ratchet_still_refuses_every_other_key(key, value):
    eng = _engine()
    why = eng._mirror_ratchet(cf, "/x/.claude-bots", {"hooks": {}},
                              {"hooks": {}, key: value}, DEFAULT)
    assert why and "a key other than hooks, enabledPlugins, extraKnownMarketplaces" in why


@pytest.mark.parametrize("after, part", [
    ({"enabledPlugins": {"other@kipi": True}}, "not a plugin the default enables"),
    ({"enabledPlugins": {PLUGIN: "yes"}}, "not a plugin the default enables"),
    ({"extraKnownMarketplaces": {"kipi": {"source": {"source": "github", "repo": "a/b",
                                                     "headers": {"Authorization": "t"}}}}},
     "carries more than a source location"),
    ({"extraKnownMarketplaces": {"elsewhere": {"source": {"source": "github", "repo": "a/b"}}}},
     "no marketplace of a default plugin"),
])
def test_the_ratchet_allows_only_the_default_plugins_and_their_sources(after, part):
    eng = _engine()
    why = eng._mirror_ratchet(cf, "/x/.claude-bots", {"hooks": {}}, dict(after, hooks={}), DEFAULT)
    assert why and part in why, why


def test_the_ratchet_never_flips_a_backup_value():
    eng = _engine()
    why = eng._mirror_ratchet(cf, "/x/.claude-bots",
                              {"hooks": {}, "enabledPlugins": {PLUGIN: False}},
                              {"hooks": {}, "enabledPlugins": {PLUGIN: True}}, DEFAULT)
    assert why and "enabledPlugins %s would change" % PLUGIN in why
    ok = eng._mirror_ratchet(cf, "/x/.claude-bots", {"hooks": {}},
                             {"hooks": {}, "enabledPlugins": {PLUGIN: True},
                              "extraKnownMarketplaces": {"kipi": {"source": {
                                  "source": "github", "repo": "example/kipi"}}}}, DEFAULT)
    assert ok is None


# ------------------------------------------------- agents the mirror must carry ----
# ASK-7398, measured 2026-12-19: usage-pacer moved runs onto ~/.claude-routines, which
# had no agents/. The reply lane's `claude --agent ryan` exited 1 there, and every chief
# comment draft failed. The mirror copies the default's user agents; may_switch refuses
# to move an --agent run to a login that lacks the agent.
RYAN = b"---\nname: ryan\ndescription: investigator\n---\n\nBody \xe2\x80\x94 bytes.\n"


def _agent(config_dir, name, body):
    d = Path(config_dir) / "agents"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(body)


@pytest.fixture
def agent_gap(logins):
    _agent(logins / ".claude", "ryan.md", RYAN)
    _agent(logins / ".claude", "cole.md.bak-1", b"not an agent")
    (logins / "repo").mkdir()
    return logins


def test_mirror_copies_default_agents_byte_identical(agent_gap):
    routines = agent_gap / ".claude-routines" / "agents"
    assert not routines.exists()
    p = _mirror(agent_gap / "repo")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "routines +0 hook(s) +0 plugin(s) +1 agent(s)" in p.stdout, p.stdout
    for login in (".claude-routines", ".claude-bots"):
        assert (agent_gap / login / "agents" / "ryan.md").read_bytes() == RYAN
        assert not (agent_gap / login / "agents" / "cole.md.bak-1").exists()  # *.md only
    again = _mirror(agent_gap / "repo")
    assert again.returncode == 0 and "already-applied" in again.stdout, again.stdout


def test_mirror_never_overwrites_a_backup_own_agent(agent_gap):
    _agent(agent_gap / ".claude-bots", "ryan.md", b"---\nname: ryan\n---\nbots own\n")
    p = _mirror(agent_gap / "repo")
    assert p.returncode == 0, p.stdout
    assert (agent_gap / ".claude-bots" / "agents" / "ryan.md").read_bytes() == \
        b"---\nname: ryan\n---\nbots own\n"
    assert "1 agent(s) differ: bots: agent ryan.md differs" in p.stdout, p.stdout


def test_mirror_reverts_an_agent_that_lands_different(agent_gap, monkeypatch, capsys):
    # Negative self-test of the read-back: a torn agent write is removed, and the
    # agents/ dir the run created goes with it.
    eng = _engine()
    monkeypatch.setattr(eng, "_write_agent",
                        lambda path, data: Path(path).write_bytes(data[:10]))
    assert eng.main(["--mirror-logins", "--root", str(agent_gap / "repo")]) == 3
    assert "landed different" in capsys.readouterr().out
    assert not (agent_gap / ".claude-bots" / "agents").exists()
    assert not (agent_gap / ".claude-routines" / "agents").exists()


def test_may_switch_refuses_an_agent_run_to_a_login_without_the_agent(agent_gap):
    src, dst = str(agent_gap / ".claude"), str(agent_gap / ".claude-routines")
    for cmd in (["claude", "-p", "--agent", "ryan"], ["claude", "-p", "--agent=ryan"],
                ["claude", "-p", "--agent", "ryan", "--tools", ""]):
        assert cf.may_switch(cmd, src, dst) == "routines lacks agent ryan of default", cmd
    assert cf.may_switch(["claude", "-p", "x"], src, dst) is None
    # An agent the source does not carry either (project or plugin agent) is no gap.
    assert cf.may_switch(["claude", "-p", "--agent", "cole"], src, dst) is None
    _agent(agent_gap / ".claude-routines", "investigator.md", RYAN)  # matched by name:
    assert cf.may_switch(["claude", "-p", "--agent", "ryan"], src, dst) is None


def test_parity_sees_the_agent_gap_the_gate_refuses_and_the_mirror_closes(agent_gap):
    # PR #1279 round 1: may_switch refused the move while --parity printed ok, exit 0.
    assert "routines lacks 1 agent(s) of default: ryan" in cf.parity()
    p = _cli()
    assert p.returncode != 0 and "ok" not in p.stdout.split(":")[0], p.stdout
    assert _mirror(agent_gap / "repo").returncode == 0
    assert cf.parity() == []
