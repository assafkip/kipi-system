"""ASK-6962: a destructive flag built at runtime is denied, not waved through.

THE DEFECT, measured on main 40945d01: the argv scan tokenises on whitespace and
expands nothing, so `F=-rf; rm $F DIR` and `git push $(echo --force) origin main`
were allowed. The rule now: before `--`, an unquoted operand starting with `$`
or a backtick denies rm and git push, because its value can be a flag.

Drives the repo hook under a fake HOME; nothing is executed. The allow cases are
the negative controls: a quoted "$FILE", `--` before the variable, and a plain
literal push.
"""
import json
import os
import pathlib
import subprocess
import tempfile

import pytest

HOOK = pathlib.Path(__file__).resolve().parents[1] / "hooks" / "destructive-op-deny.sh"
RM = "r" + "m"
RF = "-" + "rf"


def decide(command):
    home = tempfile.mkdtemp(prefix="rtflags-")
    os.makedirs(os.path.join(home, ".claude", "audit"), exist_ok=True)
    env = dict(os.environ, HOME=home)
    env.pop("ALLOW_DESTRUCTIVE", None)
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/tmp"}
    proc = subprocess.run(["bash", str(HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True, env=env, timeout=30)
    out = proc.stdout.strip()
    if not out:
        return "allow"
    return json.loads(out)["hookSpecificOutput"].get("permissionDecision", "allow")


DENY = [
    f"F={RF}; {RM} $F /tmp/x",
    f"{RM} ${{F}} /tmp/x",
    f"{RM} $(echo {RF}) /tmp/x",
    "git push $(echo --" + "force) origin main",
    "git push $FLAGS origin main",
    # the rescan switch must not leak into a later stage
    f'{RM} "$A"; {RM} $F /tmp/x',
]

ALLOW = [
    f'{RM} "$FILE"',
    f'{RM} -- "$FILE"',
    f"{RM} -- $FILE",
    f"{RM} /tmp/$NAME.txt",
    "git push origin feature",
    "echo $HOME",
]


@pytest.mark.parametrize("command", DENY)
def test_runtime_built_flag_is_denied(command):
    assert decide(command) == "deny", command


@pytest.mark.parametrize("command", ALLOW)
def test_quoted_or_terminated_operand_still_passes(command):
    assert decide(command) == "allow", command
