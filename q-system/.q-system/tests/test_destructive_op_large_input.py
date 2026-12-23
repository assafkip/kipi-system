"""Large input is matched like small input (ASK-7854).

Every case is a pair: the same command, short and long, must get the same answer. The
commands are text on the hook's stdin; nothing executes them.

HOOK_UNDER_TEST points the cases at another copy of the hook (origin/main: red).
"""
import json
import os
import pathlib
import plistlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
UNDER_TEST = None
HOOK = pathlib.Path(os.environ.get(
    "HOOK_UNDER_TEST", ROOT / "q-system/.q-system/hooks/destructive-op-deny.sh"))

# 72 KB, over any pipe buffer (64 KB on Linux), in few lines: the guard's work grows per line.
LONG_LINE = " ".join("x" * 100 for _ in range(120))
LONG_LINES = "\n" + "\n".join("# " + LONG_LINE for _ in range(6))
LONG_WORD = " " + LONG_LINE * 6


@pytest.fixture(scope="module", autouse=True)
def patient_hook(tmp_path_factory):
    """The reviewed source with a longer time budget. These cases look at matching. On a busy
    machine the 3 s budget answers first and refuses, whatever the matching did."""
    global UNDER_TEST
    text = HOOK.read_text()
    assert text.count('"$_chk_i" -lt 30 ]') == 1, "the time budget moved; update this copy"
    UNDER_TEST = tmp_path_factory.mktemp("hook") / HOOK.name
    UNDER_TEST.write_text(text.replace('"$_chk_i" -lt 30 ]', '"$_chk_i" -lt 500 ]'))


def decide(home, tool, tool_input):
    payload = json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": str(home)})
    env = {k: v for k, v in os.environ.items() if k != "ALLOW_DESTRUCTIVE"}
    env["HOME"] = str(home)  # the audit log stays out of the real one
    got = subprocess.run(["/bin/bash", str(UNDER_TEST)], input=payload, capture_output=True,
                         text=True, env=env, timeout=60)
    if got.returncode == 2:
        return "deny", got.stderr
    if not got.stdout.strip():
        return "allow", ""
    out = json.loads(got.stdout)["hookSpecificOutput"]
    return out.get("permissionDecision", "allow"), out.get("permissionDecisionReason", "")


# name, command, padding, answer, words of the rule that must be the one answering
CASES = [
    ("pattern list", "mkfs.ext4 /dev/example", LONG_LINES, "deny", "destructive pattern"),
    ("fleet patterns over the whole command", 'rsync -a "a&b/" --delete c/', LONG_LINES,
     "deny", "fleet-wide delete"),
    ("fleet patterns per stage, long stage", "rsync -a --delete a/ b/", LONG_WORD,
     "deny", "fleet-wide delete"),
    ("fleet patterns per stage, long command", "rsync -a --delete a/ b/", LONG_LINES,
     "deny", "fleet-wide delete"),
    ("preview, long stage", "rsync -an --delete a/ b/", LONG_WORD, "allow", ""),
    ("preview, long command", "rsync -an --delete a/ b/", LONG_LINES, "allow", ""),
    ("ordinary command", "ls -la", LONG_LINES, "allow", ""),
]


@pytest.mark.parametrize("command,padding,answer,rule", [c[1:] for c in CASES],
                         ids=[c[0] for c in CASES])
def test_a_long_command_gets_the_answer_of_the_short_one(tmp_path, command, padding, answer, rule):
    for text in (command, command + padding):
        got, why = decide(tmp_path, "Bash", {"command": text})
        assert got == answer and rule in why, (len(text), got, why[:200])


@pytest.mark.parametrize("width", [3, 200], ids=["short words", "long words"])
def test_past_the_word_limit_the_named_programs_are_still_seen(tmp_path, width):
    got, why = decide(tmp_path, "Bash",
                      {"command": "git status\n" + "\n".join("x" * width for _ in range(1100))})
    assert got == "deny" and "words" in why, (got, why[:200])


@pytest.mark.parametrize("tail", ["", "x" * 80_000], ids=["short name", "long name"])
def test_a_long_tool_name_gets_the_answer_of_the_short_one(tmp_path, tail):
    answer, reason = decide(tmp_path, "mcp__example__delete_item" + tail, {})
    assert answer == "deny"
    assert len(reason) < 6000  # it goes to jq as one argument, and Linux caps one at 128 KB
    assert decide(tmp_path, "mcp__example__read_item" + tail, {})[0] == "allow"


@pytest.mark.parametrize("tail", ["", LONG_LINES.replace("# ", ": ")], ids=["short script", "long script"])
def test_a_job_that_runs_a_long_script_gets_the_answer_of_a_short_one(tmp_path, tail):
    answers = {}
    for label, line in (("sync", "bash /x/kipi-update.sh"), ("plain", "echo hi")):
        script = tmp_path / f"{label}.sh"
        script.write_text("#!/bin/bash\n" + line + tail + "\n")
        job = tmp_path / f"com.kipi.{label}.plist"
        job.write_bytes(plistlib.dumps({"Label": f"com.kipi.{label}",
                                        "ProgramArguments": ["/bin/bash", str(script)]}))
        answers[label] = decide(tmp_path, "Bash", {"command": f"launchctl load {job}"})[0]
    assert answers == {"sync": "deny", "plain": "allow"}


def test_every_pattern_check_reads_its_whole_input():
    """One rule for every line, so the next pattern added keeps to it."""
    lines = [line.strip() for line in HOOK.read_text().splitlines() if not line.strip().startswith("#")]
    assert not [line for line in lines if re.search(r"\|\s*grep\s+-[A-Za-z]*q", line)]
