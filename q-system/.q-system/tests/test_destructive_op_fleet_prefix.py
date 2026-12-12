"""ASK-6956: a fleet sync or rsync delete is denied however the command is spelled.

THE DEFECT, measured on main 40945d01: FLEET_DENY anchors the updater at command
position, so `X=1 bash ./kipi-update.sh` and `sudo -u root bash kipi-update.sh`
matched nothing (18 real fleet updates ran that way on 2026-08-14). rsync's
`--del` is a delete flag the `--delete` literal missed. An inline
`ALLOW_DESTRUCTIVE=1 <script>` passed because the hook reads the bypass only
from its own environment.

Every case drives the repo hook under a fake HOME, so no audit log, capability
token or live instance is reached. Nothing is executed: the hook only decides.
The allow cases are the negative controls: reads and previews must still pass.
"""
import json
import os
import pathlib
import subprocess
import tempfile

import pytest

HOOK = pathlib.Path(__file__).resolve().parents[1] / "hooks" / "destructive-op-deny.sh"
UPD = "kipi-" + "update.sh"


def decide(command):
    home = tempfile.mkdtemp(prefix="fleetprefix-")
    os.makedirs(os.path.join(home, ".claude", "audit"), exist_ok=True)
    env = dict(os.environ, HOME=home)
    env.pop("ALLOW_DESTRUCTIVE", None)
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/tmp"}
    proc = subprocess.run(["bash", str(HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True, env=env, timeout=30)
    out = proc.stdout.strip()
    if proc.returncode == 2:
        return "deny"
    if not out:
        return "allow"
    return json.loads(out)["hookSpecificOutput"].get("permissionDecision", "allow")


DENY = [
    "X=1 bash ./" + UPD,
    "sudo -u root bash " + UPD,
    "OUT=$(X=1 bash ~/projects/kipi-system/" + UPD + " --only foo)",
    "timeout 600 bash ./" + UPD,
    "env -i PATH=/bin ./" + UPD,
    "rsync -a --del a/ b/",
    "sudo rsync -a --delete a/ b/",
    "rsync -a --delete-after a/ b/",
    "ALLOW_DESTRUCTIVE=1 bash ~/.config/kipi/consulting-sync-run.sh",
    "export ALLOW_DESTRUCTIVE=1",
]

ALLOW = [
    "rsync -a a/ b/",
    "rsync -a --delay-updates a/ b/",
    "kipi update --dry",
    "X=1 bash ./" + UPD + " --dry-run",
    "sed -n '1,20p' " + UPD,
    "cat ./" + UPD,
    "sudo cat ./" + UPD,
    "grep -n ALLOW_DESTRUCTIVE= hook.sh",
    "ls -la /tmp",
]


@pytest.mark.parametrize("command", DENY)
def test_prefixed_fleet_or_delete_is_denied(command):
    assert decide(command) == "deny", command


@pytest.mark.parametrize("command", ALLOW)
def test_read_preview_and_plain_copy_still_pass(command):
    assert decide(command) == "allow", command
