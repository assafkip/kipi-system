"""ASK-7106: the checkout-follow job brings enabled kipi plugins up to main.

Scar, 2026-12-15: prd-os, kipi-dsse and kipi-core went stale after every version bump
until someone ran `claude plugin update`, and the new-setup check then refused agents.

Every run here uses a temp HOME, a temp skeleton, a stub `claude` and a stub apply
script that only record their argv. Nothing reaches the real install.
"""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

QS = Path(__file__).resolve().parents[1]
FOLLOW = QS / "scripts" / "plugin-follow.py"
CHECKOUT_FOLLOW = QS / "scripts" / "checkout-follow.py"


def _setup(tmp_path, installed, on_main, enabled, claude_rc=0):
    home, skel = tmp_path / "home", tmp_path / "skel"
    (home / ".claude/plugins").mkdir(parents=True)
    (home / ".claude/settings.json").write_text(json.dumps({"enabledPlugins": enabled}))
    rows = {"%s@kipi" % n: [{"scope": "user", "version": v}] for n, v in installed.items()}
    (home / ".claude/plugins/installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": rows}))
    for n, v in on_main.items():
        d = skel / "plugins" / n / ".claude-plugin"
        d.mkdir(parents=True)
        (d / "plugin.json").write_text(json.dumps({"name": n, "version": v}))
    calls = tmp_path / "calls.txt"
    claude = tmp_path / "claude"
    claude.write_text("#!/bin/bash\necho \"claude $*\" >> %s\nexit %d\n" % (calls, claude_rc))
    claude.chmod(0o755)
    apply = tmp_path / "apply.sh"
    apply.write_text("echo \"apply $*\" >> %s\n" % calls)
    env = dict(os.environ, KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel),
               KIPI_CLAUDE_BIN=str(claude), KIPI_PLUGIN_FOLLOW_APPLY=str(apply))
    return env, calls


def _run(env):
    return subprocess.run([sys.executable, str(FOLLOW)], capture_output=True, text=True, env=env)


def test_updates_only_the_enabled_lagging_plugin_then_mirrors_logins(tmp_path):
    env, calls = _setup(tmp_path,
                        installed={"prd-os": "0.33.4", "kipi-core": "1.2.0", "kipi-dsse": "0.1.0"},
                        on_main={"prd-os": "0.33.6", "kipi-core": "1.2.0", "kipi-dsse": "0.2.0"},
                        enabled={"prd-os@kipi": True, "kipi-core@kipi": True, "kipi-dsse@kipi": False})
    r = _run(env)
    assert r.returncode == 0, r.stderr
    assert calls.read_text().splitlines() == [
        "claude plugin marketplace update kipi",
        "claude plugin update prd-os@kipi --scope user",
        "apply --mirror-logins",
    ]
    assert "prd-os 0.33.4 -> 0.33.6" in r.stdout


def test_nothing_runs_when_every_install_is_current(tmp_path):
    env, calls = _setup(tmp_path, installed={"prd-os": "0.34.0"}, on_main={"prd-os": "0.33.6"},
                        enabled={"prd-os@kipi": True})
    assert _run(env).returncode == 0
    assert not calls.exists()


def test_a_failed_update_is_logged_not_fatal_and_not_retried_every_tick(tmp_path):
    env, calls = _setup(tmp_path, installed={"prd-os": "0.33.4"}, on_main={"prd-os": "0.33.6"},
                        enabled={"prd-os@kipi": True}, claude_rc=1)
    r = _run(env)
    assert r.returncode == 0
    assert "exit 1" in r.stdout and "still lagging" in r.stdout
    assert "apply" not in calls.read_text()          # no mirror when nothing was updated
    first = calls.read_text()
    assert _run(env).returncode == 0
    assert calls.read_text() == first                # inside RETRY_S: not run again


def _load_checkout_follow():
    spec = importlib.util.spec_from_file_location("checkout_follow", CHECKOUT_FOLLOW)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tick(tmp_path, policy):
    marker = tmp_path / "ran"
    stub = tmp_path / "stub.py"
    stub.write_text("open(%r, 'w').write('x')\nprint('plugin-follow: stub ran')\n" % str(marker))
    (tmp_path / "policy.json").write_text(json.dumps(policy))
    (tmp_path / "registry.json").write_text(json.dumps({"instances": {}}))
    env = dict(os.environ, KIPI_CHECKOUT_FOLLOW_POLICY=str(tmp_path / "policy.json"),
               KIPI_CHECKOUT_FOLLOW_STATE=str(tmp_path / "state"), KIPI_PLUGIN_FOLLOW=str(stub),
               KIPI_INSTANCE_REGISTRY=str(tmp_path / "registry.json"), KIPI_NOTIFY="/usr/bin/true")
    r = subprocess.run([sys.executable, str(CHECKOUT_FOLLOW)], capture_output=True, text=True, env=env)
    return r, marker


def test_checkout_follow_runs_the_step_only_when_the_policy_opts_in(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    r, marker = _tick(a, {"targets": {}, "plugin_follow": True})
    assert r.returncode == 0, r.stdout + r.stderr
    assert marker.exists() and "stub ran" in r.stdout
    r, marker = _tick(b, {"targets": {}})
    assert r.returncode == 0, r.stdout + r.stderr
    assert not marker.exists()


def test_the_live_policy_opts_in():
    assert json.loads((QS / "checkout-follow.json").read_text()).get("plugin_follow") is True
