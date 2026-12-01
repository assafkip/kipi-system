"""apply-claude-changes --mirror-login-hooks: add-only hook sync between Claude logins.

ASK-6072, RULE-2026-11-30-S: "Whenever one of them runs out, the other one should be
the one to run on as a backup." claude_failover moves a tool-using run only to a login
carrying every hook of the one it leaves. Measured 2026-11-30: the two backup logins
lacked 25 gate hooks of default, and the engine refused the sync with "edit path is
outside .claude/". These tests pin the one door that was opened for it: append hook
groups to a LISTED login, nothing else, and restore on a failed read-back.

Every path here is under tmp_path with HOME redirected, so no test reads or writes a
live login. Hook commands carry no machine path (this repo is public).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
ENGINE = SCRIPTS / "apply_claude_changes.py"
sys.path.insert(0, str(SCRIPTS))
import apply_claude_changes as acc  # noqa: E402
import claude_failover as cf  # noqa: E402

GATES = ["bash hooks/destructive-op-deny.sh", "python3 hooks/linear_gate.py",
         "python3 hooks/rule_gate.py"]
BACKUP_ONLY = "python3 hooks/new-view-gate.py"
# Reads state only the default login writes; listed in login_local_hooks (PR #973 r1).
LOCAL = "python3 hooks/usage-stop-95.py"


def _write(d, commands, extra=None, matcher="*"):
    d.mkdir(parents=True, exist_ok=True)
    body = {"hooks": {"PreToolUse": [
        {"matcher": matcher, "hooks": [{"type": "command", "command": c} for c in commands]}]}}
    body.update(extra or {})
    (d / "settings.json").write_text(json.dumps(body, indent=2))


@pytest.fixture
def world(tmp_path, monkeypatch):
    home = tmp_path / "home"
    root = tmp_path / "repo"
    (root / ".claude").mkdir(parents=True)
    cfg = root / "q-system" / ".q-system" / "config"
    cfg.mkdir(parents=True)
    (cfg / "claude-accounts.json").write_text(json.dumps(
        {"accounts": ["~/.claude-bots", "~/.claude-routines", "~/.claude"],
         "login_local_hooks": [{"script": "usage-stop-95.py", "why": "default's usage"}]}))
    _write(home / ".claude", GATES + [LOCAL],
           extra={"model": "opus", "permissions": {"allow": ["Read"]}})
    _write(home / ".claude-bots", [BACKUP_ONLY], extra={"theme": "dark"})
    _write(home / ".claude-routines", [BACKUP_ONLY], extra={"theme": "dark"})
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KIPI_CLAUDE_ACCOUNTS", str(cfg / "claude-accounts.json"))
    monkeypatch.setenv("KIPI_NOTIFY", "/usr/bin/true")
    return home, root


def _run(root, home, *args):
    env = dict(os.environ, HOME=str(home), KIPI_NOTIFY="/usr/bin/true")
    return subprocess.run([sys.executable, str(ENGINE), *args, "--root", str(root)],
                          env=env, capture_output=True, text=True)


def _snap(home):
    return {d: (home / d / "settings.json").read_bytes()
            for d in (".claude", ".claude-bots", ".claude-routines")}


def _commands(path):
    out = set()
    for groups in json.loads(path.read_text())["hooks"].values():
        for g in groups:
            out |= {h["command"] for h in g["hooks"]}
    return out


def test_hook_add_to_listed_login_is_applied(world):
    home, root = world
    before = {d: json.loads(b) for d, b in _snap(home).items()}
    proc = _run(root, home, "--mirror-login-hooks")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OK applied login-hook-mirror" in proc.stdout
    for d in before:
        after = json.loads((home / d / "settings.json").read_text())
        want = set(GATES) | {BACKUP_ONLY} | ({LOCAL} if d == ".claude" else set())
        assert _commands(home / d / "settings.json") == want
        # add-only: every key and every existing group is the old one, in place
        assert {k: v for k, v in after.items() if k != "hooks"} == \
            {k: v for k, v in before[d].items() if k != "hooks"}
        old = before[d]["hooks"]["PreToolUse"]
        assert after["hooks"]["PreToolUse"][:len(old)] == old
    # the enforcer this exists for is green on the result
    assert cf.parity(default=str(home / ".claude"),
                     listed=[str(home / ".claude-bots"), str(home / ".claude-routines")]) == []
    # backup outside the repo, never under it
    assert list((home / ".config" / "kipi" / "login-hook-mirror" / "backups").iterdir())
    again = _run(root, home, "--mirror-login-hooks")
    assert again.returncode == 0 and "already-applied" in again.stdout


def test_unlisted_dir_is_refused(world, tmp_path):
    home, root = world
    # a login dir that exists but is not listed is never touched
    _write(home / ".claude-extra", [])
    extra = (home / ".claude-extra" / "settings.json").read_bytes()
    assert _run(root, home, "--mirror-login-hooks").returncode == 0
    assert (home / ".claude-extra" / "settings.json").read_bytes() == extra

    # a list entry outside the ~/.claude[-name] fence refuses the whole run
    snap = _snap(home)
    (home / ".ssh").mkdir()
    _write(home / ".ssh", [])
    cfg = root / "q-system" / ".q-system" / "config" / "claude-accounts.json"
    cfg.write_text(json.dumps({"accounts": ["~/.claude", "~/.ssh"]}))
    proc = _run(root, home, "--mirror-login-hooks")
    assert proc.returncode == 2 and "is not ~/.claude or ~/.claude-<name>" in proc.stdout
    assert _snap(home) == snap

    # a proposal still cannot name a login dir, by any spelling
    for target in ("../home/.claude-bots/settings.json", ".claude-bots/settings.json",
                   str(home / ".claude-bots" / "settings.json")):
        prop = tmp_path / "p.json"
        prop.write_text(json.dumps({"schema_version": 1, "slug": "x", "reason": "r", "edits": [
            {"file": target, "op": "append", "insert": "x", "reason": "r"}]}))
        proc = _run(root, home, str(prop))
        assert proc.returncode == 2 and "REFUSED" in proc.stdout, target
    assert _snap(home) == snap


def test_modify_or_remove_on_a_login_is_refused(world, tmp_path, monkeypatch):
    home, root = world
    base = json.loads((home / ".claude" / "settings.json").read_text())
    removed = json.loads(json.dumps(base))
    removed["hooks"]["PreToolUse"][0]["hooks"].pop()
    modified = json.loads(json.dumps(base))
    modified["hooks"]["PreToolUse"][0]["hooks"][0]["command"] += " || true"
    rekeyed = json.loads(json.dumps(base))
    rekeyed["permissions"]["allow"].append("Bash")
    for bad, why in ((removed, "modified or removed"), (modified, "modified or removed"),
                     (rekeyed, "other than hooks")):
        with pytest.raises(acc.Refusal, match=why):
            acc.verify_login_add_only("~/.claude", base, bad)

    snap = _snap(home)
    # the proposal path's non-additive op cannot reach a login either
    prop = tmp_path / "p.json"
    prop.write_text(json.dumps({"schema_version": 1, "slug": "x", "reason": "r", "edits": [
        {"file": ".claude-bots/settings.json", "op": "replace", "anchor": "new-view",
         "insert": "x", "reason": "r"}]}))
    proc = _run(root, home, str(prop))
    assert proc.returncode == 2 and "outside .claude/" in proc.stdout
    proc = _run(root, home, "--mirror-login-hooks", str(prop))
    assert proc.returncode == 2 and "takes no proposal" in proc.stdout
    assert _snap(home) == snap

    # a mirror that tried to drop a hook is refused before any write
    # last: an in-process main() holds the apply lock until the test ends
    real = acc.mirror_hooks

    def dropping(settings, *rest):
        out = real(settings, *rest)
        out[0]["hooks"]["PreToolUse"][0]["hooks"] = []
        return out
    monkeypatch.setattr(acc, "mirror_hooks", dropping)
    with pytest.raises(acc.Refusal, match="modified or removed"):
        acc.main(["--mirror-login-hooks", "--root", str(root)])
    assert _snap(home) == snap


def test_auto_revert_on_failed_validation(world, monkeypatch, capsys):
    home, root = world
    snap = _snap(home)
    real = acc._write_login
    calls = []

    def torn(path, text, *rest):
        # first login lands fine, the second lands without its pre-existing hook
        calls.append(path)
        if len(calls) == 2:
            data = json.loads(text)
            data["hooks"]["PreToolUse"][0]["hooks"] = []
            text = json.dumps(data)
        real(path, text, *rest)
    monkeypatch.setattr(acc, "_write_login", torn)
    rc = acc.main(["--mirror-login-hooks", "--root", str(root)])
    assert rc == 3
    assert "REVERTED login-hook-mirror" in capsys.readouterr().out
    assert len(calls) >= 2
    assert _snap(home) == snap


def test_auto_revert_when_a_login_still_lacks_hooks(world, monkeypatch, capsys):
    """A write that removes nothing but lands short is a failed sync, not a success."""
    home, root = world
    snap = _snap(home)
    real = acc._write_login
    calls = []

    def short(path, text, *rest):
        calls.append(path)
        if len(calls) == 2:
            text = snap[os.path.basename(os.path.dirname(path))].decode()
        real(path, text, *rest)
    monkeypatch.setattr(acc, "_write_login", short)
    assert acc.main(["--mirror-login-hooks", "--root", str(root)]) == 3
    assert "still lack hooks" in capsys.readouterr().out
    assert _snap(home) == snap


def test_a_login_without_settings_gets_one(world):
    home, root = world
    (home / ".claude-routines" / "settings.json").unlink()
    assert _run(root, home, "--mirror-login-hooks").returncode == 0
    assert _commands(home / ".claude-routines" / "settings.json") == set(GATES) | {BACKUP_ONLY}


def test_a_login_that_moves_while_staging_is_refused(world, monkeypatch):
    home, root = world
    real = acc.mirror_hooks
    moved = b'{"theme": "light"}'

    def racing(settings, *rest):
        (home / ".claude-bots" / "settings.json").write_bytes(moved)  # Claude Code wrote
        return real(settings, *rest)
    monkeypatch.setattr(acc, "mirror_hooks", racing)
    snap = _snap(home)
    with pytest.raises(acc.Refusal, match="changed while staging"):
        acc.main(["--mirror-login-hooks", "--root", str(root)])
    assert (home / ".claude-bots" / "settings.json").read_bytes() == moved
    assert _snap(home)[".claude"] == snap[".claude"]


def test_a_failed_restore_still_reports_one_line(world, monkeypatch, capsys):
    home, root = world
    (home / ".claude-bots" / "settings.json").chmod(0o600)
    real = acc._write_login
    calls = []

    def broken(path, text, *rest):
        calls.append(path)
        if len(calls) == 2:
            raise OSError(28, "No space left on device")
        if len(calls) > 3:  # the restores: the first fails, the rest must still run
            if len(calls) == 4:
                raise OSError(28, "No space left on device")
        real(path, text, *rest)
    monkeypatch.setattr(acc, "_write_login", broken)
    assert acc.main(["--mirror-login-hooks", "--root", str(root)]) == 3
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and out.startswith("REVERT-FAILED login-hook-mirror")


def test_revert_keeps_the_file_mode(world, monkeypatch):
    home, root = world
    for d in (".claude", ".claude-bots", ".claude-routines"):
        (home / d / "settings.json").chmod(0o600)
    snap = _snap(home)
    real = acc._write_login
    calls = []

    def torn(path, text, *rest):
        calls.append(path)
        if len(calls) == 2:
            text = "{}"
        real(path, text, *rest)
    monkeypatch.setattr(acc, "_write_login", torn)
    assert acc.main(["--mirror-login-hooks", "--root", str(root)]) == 3
    assert _snap(home) == snap
    for d in snap:
        assert (home / d / "settings.json").stat().st_mode & 0o777 == 0o600


def test_revert_removes_a_settings_file_the_mirror_created(world, monkeypatch):
    home, root = world
    (home / ".claude-routines" / "settings.json").unlink()
    real = acc._write_login

    def torn(path, text, *rest):
        if path.endswith(os.path.join(".claude-routines", "settings.json")):
            text = "{}"  # lands without the hooks it was meant to gain
        real(path, text, *rest)
    monkeypatch.setattr(acc, "_write_login", torn)
    assert acc.main(["--mirror-login-hooks", "--root", str(root)]) == 3
    assert not (home / ".claude-routines" / "settings.json").exists()


def test_a_bad_local_hook_list_is_strict_not_a_crash(world, tmp_path):
    home, root = world
    cfg = tmp_path / "accounts.json"
    cfg.write_text(json.dumps({"accounts": [], "login_local_hooks": 5}))
    os.environ["KIPI_CLAUDE_ACCOUNTS"] = str(cfg)  # monkeypatched by world, restored after
    # strict side: the local hook counts, so a backup without it lacks it
    assert LOCAL in cf._hooks(str(home / ".claude"))
    (root / "q-system" / ".q-system" / "config" / "claude-accounts.json").write_text(
        json.dumps({"accounts": ["~/.claude", "~/.claude-bots"], "login_local_hooks": 5}))
    proc = _run(root, home, "--mirror-login-hooks")
    assert proc.returncode == 2 and "login_local_hooks" in proc.stdout
