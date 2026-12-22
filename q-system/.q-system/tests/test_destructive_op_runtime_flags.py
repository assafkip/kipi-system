"""ASK-6962: a destructive flag built at runtime is denied, not waved through.

THE DEFECT, measured on main 40945d01: the argv scan tokenises on whitespace and
expands nothing, so `F=-rf; rm $F DIR` and `git push $(echo --force) origin main`
were allowed. The rule now: before `--`, an operand starting with `$` or a
backtick denies rm and git push, quoted or not, because its value can be a flag.
`rm "$F"` with F=-rf passes -rf as one word and rm reads it as an option
(PR #1113 review r1, major). Only `--` ends the options.

Drives the repo hook under a fake HOME; nothing is executed. The allow cases are
the negative controls: `--` before the variable and a plain literal push. A
path that contains a variable is denied before `--`: unquoted, it can split
into a second word that is a flag (PR #1116 review r2, major).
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
    # The hook only reads this HOME; removing it on return keeps a run from
    # leaving one folder per case in the temp folder (2,038 rtflags-* on 2026-12-22).
    with tempfile.TemporaryDirectory(prefix="rtflags-") as home:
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
    f"F=rf; {RM} -$F /tmp/x",
    # r2 major: `rm /tmp/x$N` with N="y -rf /" splits into -rf.
    f"{RM} /tmp/x$N",
]

ALLOW = [
    f'{RM} -- "$FILE"',
    f"{RM} -- $FILE",
    f"{RM} -- /tmp/$NAME.txt",
    "git push origin feature",
    "echo $HOME",
]


# ASK-6962 part 2 (PR #1113 review r3): every destructive git arm, and push
# after `--`, where an operand is still a refspec that can be +main or :topic.
# `--no-dry-run` in a variable cancels a literal preview flag, so the preview
# exemptions of push and clean must not run first.
PUSH = "git pu" + "sh"
GIT_DENY = [
    "F=--hard; git reset $F",
    'git reset "$F"',
    "git reset $(echo --hard) HEAD",
    "git -C /tmp/r reset $F",
    "git clean $F",
    'git clean "$F" .',
    "git clean -n $F",
    "git branch $F topic",
    'git branch "$F" topic',
    "git update-ref $F refs/heads/topic",
    PUSH + " -- origin $B",
    PUSH + ' origin -- "$B"',
    PUSH + " --dry-run $F origin main",
    "git $S --hard",
    'git "$S" --hard',
    # PR #1116 review r1, minor: a literal dash before the expansion is the
    # same runtime flag one character later; so is a subcommand built in parts.
    "V=hard; git reset --$V",
    "V=fdx; git clean -$V",
    'git clean "-$V"',
    "V=D; git branch -$V topic",
    "git update-ref -$V refs/heads/topic",
    PUSH + " --$V origin main",
    PUSH + " origin x$B",
    "S=set; git re$S --hard",
    "S=lean; git c$S -fdx",
    # PR #1116 review r2, major: an unquoted mid-word expansion splits into a
    # second word, so N="1 --hard" turns HEAD~$N into HEAD~1 --hard.
    "git reset HEAD~$N",
    "git clean .$V",
    "git branch topic$N",
    "git update-ref refs/heads/t$N HEAD",
]

# Negative controls: the safe spellings stay allowed.
GIT_ALLOW = [
    "git reset -- $FILE",
    "git reset HEAD~1",
    "git clean -n",
    "git clean -n -- $DIR",
    "git branch -d topic",
    "git branch -- $NAME",
    "git branch --show-current",
    "git update-ref refs/heads/topic HEAD",
    PUSH + " origin feature",
    PUSH + " --dry-run origin main",
    "git -C $DIR status",
    "git log --oneline $REF",
    "git diff $BASE",
    "git clean -n -- build-$N",
    "git update-ref -- refs/heads/topic HEAD",
]


@pytest.mark.parametrize("command", GIT_DENY)
def test_git_arm_runtime_operand_is_denied(command):
    assert decide(command) == "deny", command


@pytest.mark.parametrize("command", GIT_ALLOW)
def test_git_arm_literal_or_terminated_operand_passes(command):
    assert decide(command) == "allow", command


@pytest.mark.parametrize("command", DENY)
def test_runtime_built_flag_is_denied(command):
    assert decide(command) == "deny", command


@pytest.mark.parametrize("command", ALLOW)
def test_terminated_or_literal_operand_still_passes(command):
    assert decide(command) == "allow", command
