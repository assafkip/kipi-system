"""Git plan step 3, kipi-system half (ASK-7062): jobs run from their own pinned tree.

The scar. Jobs, agents and the founder all wrote into ~/projects/kipi-system, the
checkout 13 launchd jobs ran their code from. It was never clean, so git refused to
fast-forward it, and it sat 29 commits behind for two days (ASK-7023) while those jobs
ran stale code. kipi-job-pinned.sh already gives a job its own tree that only moves by
`checkout --detach origin/main` and refuses when dirty. This moves seven more jobs onto
it.

What kept five of them on the shared checkout was the registry: the shared copy of
instance-registry.json carries machine-local rows that the public origin must never
hold (ASK-7012 redacted them), so a pinned job reading its own tree's copy skipped an
active instance (PR #654 review, major). The fix keeps the code pinned and points only
the registry read at the primary checkout, resolved at run time from git-common-dir,
so no render ever names the shared checkout (test-job-checkouts.py forbids that).
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPTS = REPO / "q-system" / ".q-system" / "scripts"
TABLE = REPO / "q-system" / ".q-system" / "job-checkouts.json"
WRAPPER_REL = "q-system/.q-system/scripts/kipi-job-pinned.sh"

MOVED = [
    "com.kipi.dispatch",
    "com.kipi.fleet-full-suite-scan",
    "com.kipi.fleet-model-gate-scan",
    "com.kipi.instance-mirror-push",
    "com.kipi.linear-owner-sweep",
    "com.kipi.linear-triage-health",
    "com.kipi.new-setup-check",
]
# Every moved job that reads the registry (or, for new-setup-check, grades the primary).
READS_PRIMARY = [l for l in MOVED if l != "com.kipi.dispatch"]


def _template(label: str) -> dict:
    p = SCRIPTS / f"{label}.plist"
    text = re.sub(r"<!--.*?-->", "", p.read_text(), flags=re.S)
    return plistlib.loads(text.encode())


def test_the_seven_jobs_are_pinned_and_no_longer_exceptions():
    t = json.loads(TABLE.read_text())
    assert sorted(set(MOVED) - set(t["pinned"])) == []
    assert sorted(set(MOVED) & set(t["shared_exceptions"])) == []


def test_every_remaining_exception_names_ask_7062_and_its_blocker():
    t = json.loads(TABLE.read_text())
    for label, row in t["shared_exceptions"].items():
        if label in ("com.kipi.lessons-daily", "com.kipi.lessons-drift", "com.kipi.weekly-improve",
                     "com.kipi.voice-refresh", "com.kipi.fleet-health", "com.kipi.openloops-heartbeat"):
            assert row["ticket"] == "ASK-7062", label
            assert "step" in row["reason"], label


@pytest.mark.parametrize("label", READS_PRIMARY)
def test_registry_reading_templates_ask_for_the_primary(label):
    env = _template(label).get("EnvironmentVariables") or {}
    assert env.get("KIPI_JOB_READS_PRIMARY") == "1"


def test_dispatch_keeps_reading_its_own_tree():
    # The dispatcher and stall-sweep agree on one registry copy (stall-sweep.py:42).
    # Moving dispatch alone onto the primary copy would split them.
    env = _template("com.kipi.dispatch").get("EnvironmentVariables") or {}
    assert "KIPI_JOB_READS_PRIMARY" not in env


# --- the wrapper, in a scratch skeleton with its own bare origin --------------------------

def _git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main", *args],
                   cwd=str(cwd), check=True, capture_output=True, text=True)


@pytest.fixture
def pinned_tree(tmp_path):
    origin = tmp_path / "remote" / "kipi-system.git"
    skel = tmp_path / "skel"
    origin.parent.mkdir(parents=True)
    skel.mkdir()
    _git("init", "-q", "--bare", str(origin), cwd=tmp_path)
    _git("init", "-q", cwd=skel)
    _git("remote", "add", "origin", str(origin), cwd=skel)
    (skel / WRAPPER_REL).parent.mkdir(parents=True)
    shutil.copy(REPO / WRAPPER_REL, skel / WRAPPER_REL)
    (skel / "instance-registry.json").write_text(json.dumps({"instances": [{"name": "public"}]}))
    _git("add", "-A", cwd=skel)
    _git("commit", "-qm", "seed", cwd=skel)
    _git("push", "-q", "origin", "HEAD:main", cwd=skel)
    _git("fetch", "-q", "origin", cwd=skel)
    # The machine-local row: in the primary's working copy, never committed.
    (skel / "instance-registry.json").write_text(
        json.dumps({"instances": [{"name": "public"}, {"name": "local-only"}]}))
    tree = tmp_path / "jobs" / "com.kipi.example" / "kipi-system"
    tree.parent.mkdir(parents=True)
    _git("worktree", "add", "-q", "--detach", str(tree), "origin/main", cwd=skel)
    return skel, tree, tmp_path


def _run(tree: Path, tmp: Path, flag: str | None) -> tuple[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("KIPI_INSTANCE_REGISTRY", "KIPI_SKELETON",
                                                              "KIPI_JOB_READS_PRIMARY")}
    env.update(KIPI_JOB_PIN_LOG=str(tmp / "log" / "job-pinned.log"), KIPI_NOTIFY=str(tmp / "no-notify.sh"))
    (tmp / "log").mkdir(exist_ok=True)
    if flag is not None:
        env["KIPI_JOB_READS_PRIMARY"] = flag
    p = subprocess.run(["/bin/bash", str(tree / WRAPPER_REL), "/bin/sh", "-c",
                        'printf "%s\\n%s\\n" "${KIPI_INSTANCE_REGISTRY:-}" "${KIPI_SKELETON:-}"'],
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    reg, skel = (p.stdout.splitlines() + ["", ""])[:2]
    return reg, skel


def test_flagged_job_reads_the_primary_registry_and_grades_the_primary(pinned_tree):
    skel, tree, tmp = pinned_tree
    reg, sk = _run(tree, tmp, "1")
    assert reg and Path(reg).resolve() == (skel / "instance-registry.json").resolve()
    assert "local-only" in Path(reg).read_text()
    assert sk and Path(sk).resolve() == skel.resolve()


def test_unflagged_job_is_unchanged(pinned_tree):
    _skel, tree, tmp = pinned_tree
    assert _run(tree, tmp, None) == ("", "")


def test_no_primary_registry_falls_back_to_the_tree_and_says_so(pinned_tree):
    skel, tree, tmp = pinned_tree
    (skel / "instance-registry.json").unlink()
    assert _run(tree, tmp, "1") == ("", "")
    assert "no instance-registry.json in the primary checkout" in (tmp / "log" / "job-pinned.log").read_text()


# --- every registry reader those jobs reach honours the override -----------------------

def _load(name: str):
    path = SCRIPTS / name
    spec = importlib.util.spec_from_file_location(name.replace("-", "_").removesuffix(".py"), path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(SCRIPTS))
    return mod


def test_linear_registry_default_honours_the_override(monkeypatch, tmp_path):
    lr = _load("linear_registry.py")
    monkeypatch.delenv("KIPI_SKEL", raising=False)
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(tmp_path / "r.json"))
    assert lr.default_registry_path() == str(tmp_path / "r.json")
    monkeypatch.delenv("KIPI_INSTANCE_REGISTRY")
    assert lr.default_registry_path().endswith("/instance-registry.json")
    assert lr.default_registry_path() != str(tmp_path / "r.json")


@pytest.mark.parametrize("script", ["instance-mirror-push.py", "fleet-full-suite-scan.py", "fleet-model-gate-scan.py"])
def test_scan_and_mirror_honour_the_override(script, monkeypatch, tmp_path):
    mod = _load(script)
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(tmp_path / "r.json"))
    assert mod._registry_default() == tmp_path / "r.json"
    monkeypatch.delenv("KIPI_INSTANCE_REGISTRY")
    assert mod._registry_default().name == "instance-registry.json"
    assert mod._registry_default() != tmp_path / "r.json"
    # main() must use it: a helper nobody calls would pass the two lines above.
    assert "_registry_default()" in inspect.getsource(mod.main)


# --- logs leave the checkout, and the installer makes their directory ------------------
# Scope of step 3: the moved jobs log to ~/.local/state/kipi/kipi-system/logs/. launchd
# opens StandardOutPath itself and does not create a missing parent, so a moved log path
# with no directory is a job that fails to spawn with nothing in its own log.

STATE_LOGS = "__HOME__/.local/state/kipi/kipi-system/logs/"


@pytest.mark.parametrize("label", MOVED)
def test_moved_jobs_log_to_the_state_dir(label):
    t = _template(label)
    for key in ("StandardOutPath", "StandardErrorPath"):
        assert t[key].startswith(STATE_LOGS), (label, key, t[key])


def test_install_creates_the_log_directory(tmp_path):
    repo = tmp_path / "repo"
    scripts = repo / "q-system" / ".q-system" / "scripts"
    scripts.mkdir(parents=True)
    for name in ("install-plist.sh", "launchd-intent-verify.py"):
        shutil.copy2(SCRIPTS / name, scripts / name)
    (scripts / "com.kipi.fxlog.plist").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0">\n<dict>\n'
        '  <key>Label</key><string>com.kipi.fxlog</string>\n'
        '  <key>ProgramArguments</key>\n  <array>\n    <string>/bin/echo</string>\n  </array>\n'
        f'  <key>StandardOutPath</key><string>{STATE_LOGS}fxlog.out.log</string>\n'
        '  <key>StandardErrorPath</key><string>__HOME__/other/fxlog.err.log</string>\n'
        '</dict>\n</plist>\n')
    home = tmp_path / "home"
    home.mkdir()
    stub = tmp_path / "launchctl"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    env = dict(os.environ, HOME=str(home), KIPI_LAUNCHCTL=str(stub))
    p = subprocess.run(["bash", str(scripts / "install-plist.sh"), "com.kipi.fxlog"],
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert (home / "Library/LaunchAgents/com.kipi.fxlog.plist").is_file()
    assert (home / ".local/state/kipi/kipi-system/logs").is_dir()
    assert (home / "other").is_dir()
