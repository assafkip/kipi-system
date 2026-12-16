#!/usr/bin/env python3
"""ASK-6896: a pinned hook install names the founder repin, and TAMPER names the same one.

Every case runs in a tmp HOME with a fixture protected-manifest.json. Nothing here reads or
writes the real gate-locked folder or the real ~/.claude.

The scar: PR 1100 installed destructive-op-deny.sh, which the root-owned manifest pins.
The installer printed success, rule_gate reported TAMPER after every tool call for 14
minutes, and neither said how to clear it.
"""

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
INSTALLER = os.path.join(REPO, "q-system", ".q-system", "scripts", "install-claude-hooks.py")
HOOK_SRC = os.path.join(REPO, "q-system", ".q-system", "hooks", "destructive-op-deny.sh")
REPIN = os.path.join(HERE, "repin-protected.py")
GATE = os.path.join(HERE, "rule_gate.py")


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    (h / ".claude" / "hooks").mkdir(parents=True)
    (h / ".config" / "kipi" / "gate-locked").mkdir(parents=True)
    dst = h / ".claude" / "hooks" / "destructive-op-deny.sh"
    (h / ".claude" / "settings.json").write_text(json.dumps(
        {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": str(dst)}]}]}}))
    return h


def write_manifest(home, rows):
    p = home / ".config" / "kipi" / "gate-locked" / "protected-manifest.json"
    p.write_text(json.dumps(rows))
    return p


def install(home, *flags):
    env = dict(os.environ, HOME=str(home))
    return subprocess.run([sys.executable, INSTALLER, "--home", str(home), *flags],
                          capture_output=True, text=True, env=env, timeout=300)


def repin_lines(out):
    return [l for l in out.splitlines() if l.startswith("sudo python3 ")]


def expected_line(home, *paths):
    script = os.path.join(str(home), "projects", "kipi-system", "gates", "rule-gate",
                          "repin-protected.py")
    return "sudo python3 %s %s" % (script, " ".join(paths))


def load_gate(home, monkeypatch):
    # rule_gate reads HOME at import; a fresh module per test keeps the tmp HOME.
    monkeypatch.setenv("HOME", str(home))
    spec = importlib.util.spec_from_file_location("rule_gate_under_test_6896", GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_install_of_a_pinned_file_prints_the_exact_repin_line(home):
    dst = str(home / ".claude" / "hooks" / "destructive-op-deny.sh")
    write_manifest(home, {dst: "0" * 64})          # pinned, to bytes the install will change
    r = install(home)
    assert r.returncode == 0, r.stdout + r.stderr
    assert repin_lines(r.stdout) == [expected_line(home, dst)], r.stdout
    assert "rule_gate reports TAMPER" in r.stdout, r.stdout


def test_dry_run_prints_the_same_line_and_writes_nothing(home):
    dst = home / ".claude" / "hooks" / "destructive-op-deny.sh"
    man = write_manifest(home, {str(dst): "0" * 64})
    before = man.read_text()
    r = install(home, "--dry-run")
    assert r.returncode == 0, r.stdout + r.stderr
    assert repin_lines(r.stdout) == [expected_line(home, str(dst))], r.stdout
    assert not dst.exists() and man.read_text() == before
    # Nothing is installed yet, so no TAMPER fires now (PR #1102 review minor).
    assert "after the real install" in r.stdout and "AFTER installing" in r.stdout, r.stdout
    assert "rule_gate reports TAMPER" not in r.stdout, r.stdout


def test_already_installed_but_never_repinned_still_prints_the_line(home):
    # The PR 1100 state: the file is installed, the manifest still pins the old bytes.
    dst = str(home / ".claude" / "hooks" / "destructive-op-deny.sh")
    write_manifest(home, {dst: sha(HOOK_SRC)})
    assert repin_lines(install(home).stdout) == []          # pin matches: silent
    write_manifest(home, {dst: "1" * 64})
    r = install(home)
    assert "already installed" in r.stdout
    assert repin_lines(r.stdout) == [expected_line(home, dst)], r.stdout


def test_negative_control_an_unpinned_file_prints_no_repin_line(home):
    write_manifest(home, {str(home / "something-else.sh"): "0" * 64})
    r = install(home)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "destructive-op-deny.sh: installed" in r.stdout   # the install did happen
    assert repin_lines(r.stdout) == [] and "TAMPER" not in r.stdout, r.stdout


def test_tamper_message_names_the_same_script_and_command(home, monkeypatch):
    dst = home / ".claude" / "hooks" / "destructive-op-deny.sh"
    dst.write_text("#!/bin/bash\nexit 0\n")
    write_manifest(home, {str(dst): "0" * 64})
    gate = load_gate(home, monkeypatch)
    msg = gate.tamper_report()
    assert msg.startswith("TAMPER: ")
    assert msg.endswith(expected_line(home, str(dst))), msg
    # Same command the installer prints for the same file.
    r = install(home)
    assert repin_lines(r.stdout) == [expected_line(home, str(dst))]


def test_tamper_leaves_a_missing_file_out_of_the_repin(home, monkeypatch):
    write_manifest(home, {str(home / "gone.sh"): "0" * 64})
    msg = load_gate(home, monkeypatch).tamper_report()
    assert msg.startswith("TAMPER: ") and "sudo" not in msg, msg


def test_no_drift_no_tamper(home, monkeypatch):
    f = home / "pinned.sh"
    f.write_text("x")
    write_manifest(home, {str(f): sha(f)})
    assert load_gate(home, monkeypatch).tamper_report() is None


# ---- repin-protected.py, in a sandbox lock (KIPI_GATE_LOCK), never the real one


def repin(home, *files):
    env = dict(os.environ, KIPI_GATE_LOCK=str(home / ".config" / "kipi" / "gate-locked"))
    return subprocess.run([sys.executable, REPIN, *files], capture_output=True, text=True,
                          env=env, timeout=60)


def test_repin_updates_only_the_named_row_and_keeps_a_backup(home):
    f, other = home / "a.sh", home / "b.sh"
    f.write_text("new bytes")
    man = write_manifest(home, {str(f): "0" * 64, str(other): "f" * 64})
    r = repin(home, str(f))
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.loads(man.read_text())
    assert got == {str(f): sha(f), str(other): "f" * 64}
    baks = list(man.parent.glob("protected-manifest.json.bak-*"))
    assert len(baks) == 1 and json.loads(baks[0].read_text())[str(f)] == "0" * 64


def test_repin_refuses_a_path_the_manifest_does_not_pin(home):
    f = home / "a.sh"
    f.write_text("x")
    man = write_manifest(home, {str(home / "b.sh"): "0" * 64})
    before = man.read_text()
    r = repin(home, str(f))
    assert r.returncode == 2 and "not pinned" in r.stderr, r.stdout + r.stderr
    assert man.read_text() == before


def test_repin_refuses_a_missing_pinned_file(home):
    man = write_manifest(home, {str(home / "gone.sh"): "0" * 64})
    before = man.read_text()
    r = repin(home, str(home / "gone.sh"))
    assert r.returncode == 2, r.stdout + r.stderr
    assert man.read_text() == before


def test_end_to_end_the_printed_line_clears_tamper(home, monkeypatch):
    dst = home / ".claude" / "hooks" / "destructive-op-deny.sh"
    write_manifest(home, {str(dst): "0" * 64})
    line = repin_lines(install(home).stdout)[0]
    args = line.split()[3:]          # drop "sudo python3 <script>": the test runs our copy
    assert load_gate(home, monkeypatch).tamper_report().startswith("TAMPER")
    assert repin(home, *args).returncode == 0
    assert load_gate(home, monkeypatch).tamper_report() is None


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
