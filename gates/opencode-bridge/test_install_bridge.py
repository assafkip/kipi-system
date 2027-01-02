#!/usr/bin/env python3
"""road-06 (ASK-3829): the OpenCode safety plugin has one source, and drift is seen.

The plugin lived only in a folder on one machine, so nothing could tell whether the
installed fence was the reviewed one. These tests run the installer against folders
under tmp_path with HOME pointed there too. The live OpenCode folder is never read.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.join(HERE, "install_bridge.py")
PLUGIN = os.path.join(HERE, "claude-hook-bridge.ts")
DESTRUCTIVE = os.path.join(HERE, "..", "..", "q-system", ".q-system", "hooks", "destructive-op-deny.sh")
NAME = "claude-hook-bridge.ts"


def sha(path):
    with open(str(path), "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def clean_env(home):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("KIPI_", "OPENCODE", "XDG_")) and k != "CLAUDE_PROJECT_DIR"}
    env["HOME"] = str(home)
    return env


def run(home, *args):
    return subprocess.run([sys.executable, INSTALLER] + [str(a) for a in args],
                          capture_output=True, text=True, env=clean_env(home), timeout=60)


@pytest.fixture
def dest(tmp_path):
    folder = tmp_path / "opencode" / "plugin"
    folder.mkdir(parents=True)
    return folder


def test_check_passes_on_the_same_bytes_and_prints_the_hash(tmp_path, dest):
    shutil.copyfile(PLUGIN, str(dest / NAME))
    r = run(tmp_path, "--check", "--dest", dest)
    assert r.returncode == 0, r.stdout + r.stderr
    assert sha(PLUGIN) in r.stdout


def test_check_fails_on_one_changed_byte_and_names_both_hashes(tmp_path, dest):
    with open(PLUGIN, "rb") as fh:
        body = fh.read()
    (dest / NAME).write_bytes(body + b"\n")
    before = sha(dest / NAME)
    r = run(tmp_path, "--check", "--dest", dest)
    out = r.stdout + r.stderr
    assert r.returncode == 1, out
    assert sha(PLUGIN) in out and before in out
    assert sha(dest / NAME) == before, "--check must never write"


def test_check_fails_when_nothing_is_installed(tmp_path, dest):
    r = run(tmp_path, "--check", "--dest", dest)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "not installed" in (r.stdout + r.stderr).lower()
    assert os.listdir(str(dest)) == []


def test_a_target_that_cannot_be_read_is_never_reported_as_the_same(tmp_path, dest):
    (dest / NAME).mkdir()
    r = run(tmp_path, "--check", "--dest", dest)
    assert r.returncode == 2, r.stdout + r.stderr


def test_check_and_replace_together_is_refused_and_writes_nothing(tmp_path, dest):
    (dest / NAME).write_bytes(b"// different\n")
    before = sha(dest / NAME)
    r = run(tmp_path, "--check", "--replace", "--dest", dest)
    assert r.returncode == 2, r.stdout + r.stderr
    assert sha(dest / NAME) == before


def test_the_default_place_is_the_opencode_plugin_folder_under_home(tmp_path):
    r = run(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    folder = tmp_path / ".config" / "opencode" / "plugin"
    # OpenCode loads every .ts file in this folder, so a leftover temp or backup copy
    # would run as a second plugin.
    assert os.listdir(str(folder)) == [NAME]
    assert sha(folder / NAME) == sha(PLUGIN)
    assert run(tmp_path, "--check").returncode == 0


def test_install_keeps_a_different_installed_copy_unless_told_to_replace(tmp_path, dest):
    (dest / NAME).write_bytes(b"// a hand edit nobody copied back\n")
    before = sha(dest / NAME)
    r = run(tmp_path, "--dest", dest)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "--replace" in r.stdout + r.stderr
    assert sha(dest / NAME) == before
    r = run(tmp_path, "--replace", "--dest", dest)
    assert r.returncode == 0, r.stdout + r.stderr
    assert sha(dest / NAME) == sha(PLUGIN)
    assert os.listdir(str(dest)) == [NAME]


# The repository copy is loaded for real and asked. A text search for a guard's name
# passes on a guard that never fires.
DRIVER = """
import { pathToFileURL } from "url"
const [plugin, cwd, cases] = process.argv.slice(2)
const make = (await import(pathToFileURL(plugin).href)).default
const before = (await make({ directory: cwd }))["tool.execute.before"]
const out = {}
for (const [name, tool, args] of JSON.parse(cases)) {
  try { await before({ tool, sessionID: "t" }, { args }); out[name] = "allowed" }
  catch (e) { out[name] = String(e.message) }
}
console.log(JSON.stringify(out))
"""
CASES = [
    ["secrets-read", "read", {"filePath": "app/.env"}],
    ["secrets-bash", "bash", {"command": "cat app/.env"}],
    ["path-guard", "write", {"filePath": ".claude/settings.json", "content": "{}"}],
    ["test-budget", "bash", {"command": "python3 -m pytest tests/"}],
    ["merge-gate", "bash", {"command": "gh pr merge 1 --squash"}],
    ["destructive", "bash", {"command": "git push --force origin main"}],
    ["harmless", "bash", {"command": "ls"}],
]
REFUSALS = {
    "secrets-read": "secrets:",
    "secrets-bash": "secrets:",
    "path-guard": "path-guard:",
    "test-budget": "test-budget:",
    "merge-gate": "merge-bypass-gate:",
    "destructive": "destructive-op-deny:",
}


def test_the_repository_copy_refuses_each_forbidden_call_and_allows_a_harmless_one(tmp_path):
    node = shutil.which("node")
    # Fail, never skip: a skipped safety test reads as green.
    assert node, "node is needed to run the plugin"
    driver = tmp_path / "driver.mjs"
    driver.write_text(DRIVER)
    work = tmp_path / "work"
    work.mkdir()
    env = clean_env(tmp_path)
    env["KIPI_OPENCODE_DESTRUCTIVE"] = os.path.abspath(DESTRUCTIVE)
    r = subprocess.run([node, "--experimental-strip-types", str(driver), PLUGIN, str(work), json.dumps(CASES)],
                       capture_output=True, text=True, env=env, cwd=str(work), timeout=120)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got.pop("harmless") == "allowed"
    assert set(got) == set(REFUSALS)
    for name, label in REFUSALS.items():
        assert got[name].startswith("claude-hook-bridge: " + label), (name, got[name])


# These four guards only call a hook script. With no script in reach they are silent, so
# the test above stays green when one is dropped from GUARDS (issue review, 2026-12-23).
# Each gets a stub script that refuses, and the same stub allowing as the control.
SCRIPT_GUARDS = [
    ("KIPI_OPENCODE_RULE_GATE", "rule-gate"),
    ("KIPI_OPENCODE_FABLE_LINT", "fable-discipline-lint"),
    ("KIPI_OPENCODE_SCOPE_HOOK", "prd-os scope"),
    ("KIPI_OPENCODE_TOKEN_GUARD", "token-guard"),
]


@pytest.mark.parametrize("variable,label", SCRIPT_GUARDS)
def test_a_guard_that_calls_a_script_passes_its_refusal_on(tmp_path, variable, label):
    node = shutil.which("node")
    assert node, "node is needed to run the plugin"
    driver = tmp_path / "driver.mjs"
    driver.write_text(DRIVER)
    work = tmp_path / "work"
    work.mkdir()
    stub = tmp_path / "stub.py"
    env = clean_env(tmp_path)
    env[variable] = str(stub)
    call = json.dumps([["write", "write", {"filePath": "notes.txt", "content": "x"}]])
    answers = []
    for code in (2, 0):
        stub.write_text("import sys\nsys.stderr.write('stub says no')\nsys.exit(%d)\n" % code)
        r = subprocess.run([node, "--experimental-strip-types", str(driver), PLUGIN, str(work), call],
                           capture_output=True, text=True, env=env, cwd=str(work), timeout=120)
        assert r.returncode == 0, r.stderr
        answers.append(json.loads(r.stdout)["write"])
    assert answers == ["claude-hook-bridge: %s: stub says no" % label, "allowed"]


def test_the_repository_copy_carries_no_machine_path_or_secret():
    # This repository is public and the file came from one person's machine.
    with open(PLUGIN) as fh:
        text = fh.read()
    assert not re.search(r"/Users/|/home/[a-z]|AKIA[0-9A-Z]{8}|sk-[A-Za-z0-9]{10}"
                         r"|gh[pousr]_[A-Za-z0-9]{10}|[\w.]+@[\w-]+\.\w", text)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
