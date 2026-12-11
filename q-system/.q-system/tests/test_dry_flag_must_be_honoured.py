"""ASK-6894: a flag the command does not honour never grants the preview exemption.

2026-12-11: `kipi update --dry-run` ran a real, unapproved fleet sync. The kipi
CLI honoured only a first arg of exactly `--dry` and dropped the rest, while the
destructive-op hook exempted any command containing the substring `--dry`.

Never touches the live fleet: the CLI runs against a stub updater, the updater
runs truncated right after its arg loop, and the hook is a copy under a fake HOME.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
HOOK = ROOT / "q-system" / ".q-system" / "hooks" / "destructive-op-deny.sh"
UPD = ["kipi", "update"]  # split so this file never reads as an invocation


@pytest.fixture()
def cli(tmp_path):
    shutil.copy2(ROOT / "kipi", tmp_path / "kipi")
    (tmp_path / "kipi-update.sh").write_text('printf "%s\\n" "ARGS:$*"\n')
    return tmp_path


def _cli(d, *args):
    return subprocess.run(["bash", str(d / "kipi"), "update", *args],
                          capture_output=True, text=True, timeout=30).stdout


@pytest.mark.parametrize("flag", ["--dry", "--dry-run"])
def test_cli_passes_either_dry_spelling_as_dry_run(cli, flag):
    assert _cli(cli, flag).strip() == "ARGS:--dry-run"


def test_cli_passes_unknown_flags_through_for_the_updater_to_refuse(cli):
    assert _cli(cli, "--dryrun").strip() == "ARGS:--dryrun"
    assert _cli(cli, "--only", "brag", "--dry").strip() == "ARGS:--only brag --dry-run"


@pytest.fixture()
def updater(tmp_path):
    # Keep the updater only up to the end of its arg loop, then stop: a parse that
    # wrongly succeeds prints PARSED and exits, it never reaches a sync.
    src = (ROOT / "kipi-update.sh").read_text()
    m = re.search(r"\nwhile \[ \$# -gt 0 \]; do\n.*?\ndone\n", src, re.S)
    assert m, "arg loop not found"
    p = tmp_path / "kipi-update.sh"
    p.write_text(src[: m.end()] + 'echo "PARSED dry=$DRY_RUN only=$ONLY"\nexit 0\n')
    return p


@pytest.mark.parametrize("args", [["--dryrun"], ["--dry"], ["--only", "--dry-run"], ["x", "--dry-run"]])
def test_updater_refuses_a_dry_spelling_it_does_not_honour(updater, args, tmp_path):
    r = subprocess.run(["bash", str(updater), *args], capture_output=True, text=True,
                       timeout=30, env=dict(os.environ, HOME=str(tmp_path)))
    assert r.returncode == 1 and "PARSED" not in r.stdout, (args, r.stdout, r.stderr)


def test_updater_honours_dry_run(updater, tmp_path):
    r = subprocess.run(["bash", str(updater), "--dry-run"], capture_output=True, text=True,
                       timeout=30, env=dict(os.environ, HOME=str(tmp_path)))
    assert "PARSED dry=--dry-run" in r.stdout, r.stderr


def _hook(tmp_path, command):
    home = tmp_path / "home"
    (home / ".claude" / "audit").mkdir(parents=True, exist_ok=True)
    hook = tmp_path / "hook.sh"
    shutil.copy2(HOOK, hook)
    env = dict(os.environ, HOME=str(home))
    env.pop("ALLOW_DESTRUCTIVE", None)
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/tmp"}
    out = subprocess.run(["bash", str(hook)], input=json.dumps(payload), capture_output=True,
                         text=True, env=env, timeout=30).stdout.strip()
    return json.loads(out)["hookSpecificOutput"].get("permissionDecision") if out else "allow"


@pytest.mark.parametrize("tail", ["--dryrun", "--only x--dry", "--dry-runs", "--only brag --dry-run-later"])
def test_hook_denies_a_dry_substring_that_is_not_the_flag(tmp_path, tail):
    assert _hook(tmp_path, " ".join(UPD) + " " + tail) == "deny"


@pytest.mark.parametrize("tail", ["--dry", "--dry-run", "--only brag --dry-run"])
def test_hook_allows_the_honoured_dry_flags(tmp_path, tail):
    assert _hook(tmp_path, " ".join(UPD) + " " + tail) == "allow"
