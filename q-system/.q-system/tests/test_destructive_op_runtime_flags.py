"""ASK-6962: a destructive flag built at runtime is denied, not waved through.

THE DEFECT, measured on main 40945d01: the argv scan tokenises on whitespace and
expands nothing, so `F=-rf; rm $F DIR` and `git push $(echo --force) origin main`
were allowed. The rule now: before `--`, an operand starting with `$` or a
backtick denies rm and git push, quoted or not, because its value can be a flag.
`rm "$F"` with F=-rf passes -rf as one word and rm reads it as an option
(PR #1113 review r1, major). Only `--` ends the options.

Drives the repo hook under a fake HOME; nothing is executed. The allow cases are
the negative controls: `--` before the variable, a path that only contains a
variable, and a plain literal push.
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
# The production interpreter is the shebang's /bin/bash (3.2 on macOS).
BASH = os.environ.get("KIPI_TEST_BASH", "/bin/bash")


def decide(command):
    home = tempfile.mkdtemp(prefix="rtflags-")
    os.makedirs(os.path.join(home, ".claude", "audit"), exist_ok=True)
    env = dict(os.environ, HOME=home)
    env.pop("ALLOW_DESTRUCTIVE", None)
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/tmp"}
    proc = subprocess.run([BASH, str(HOOK)], input=json.dumps(payload),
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
    f'{RM} "$A"; {RM} $F /tmp/x',
    # PR #1113 review r1, major: quoting the operand or the program is no defence
    f'{RM} "$F" /tmp/x',
    f'{RM} "$FILE"',
    f'"{RM}" $F /tmp/x',
    "\\" + RM + " $F /tmp/x",
    'git push "$FLAGS" origin main',
]

ALLOW = [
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
def test_terminated_or_literal_operand_still_passes(command):
    assert decide(command) == "allow", command
