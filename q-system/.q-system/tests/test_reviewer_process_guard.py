"""A PR reviewer ends its own processes by id, never by name (ASK-7562).

On 2026-12-23 one reviewer's tidy-up ended every other review on the Mac. The hook is run
here the way the reviewer runs it: the command line of review-lean-settings.json, in a shell.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

HOME = Path(__file__).resolve().parents[1]
SETTINGS = HOME / "review-lean-settings.json"


def ask(command):
    """(exit code, stderr) of the wired hook for one Bash command. The command never runs."""
    hooks = [h["command"] for block in json.loads(SETTINGS.read_text())["hooks"]["PreToolUse"]
             if block["matcher"] == "Bash" for h in block["hooks"]
             if "reviewer-process-guard.py" in h["command"]]
    assert len(hooks) == 1, "the guard is not wired for the reviewer's Bash"
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    r = subprocess.run(["bash", "-c", hooks[0]], input=payload, capture_output=True, text=True,
                       env=dict(os.environ, KIPI_REVIEW_SCRIPTS=str(HOME / "scripts")), timeout=30)
    return r.returncode, r.stderr


# The first line is the command of 2026-12-23, 10:31:12 PM Pacific, as it ran.
@pytest.mark.parametrize("command", [
    'pkill -f "ttfb2.sh" 2>/dev/null; pkill -f "claude-failover.sh" 2>/dev/null; sleep 1; echo done',
    "killall claude",
    "sleep 2 && /usr/bin/pkill -9 node",
    "sudo -n pkill x",
    "bash -c 'pkill -f review'",
    "bash x.sh\npkill -f x.sh",
    "timeout 5 bash x.sh || (pkill x)",
    'kill $(pgrep -f "claude-failover.sh")',
    "kill -9 `pidof claude`",
    "pgrep -f x.sh | xargs kill",
    "pgrep -f x.sh | xargs -n1 kill -9",
    "ps aux | grep x.sh | awk '{print $2}' | xargs kill",
    "P=$(pgrep -f x.sh); kill $P",
    "for p in $(pgrep -f x.sh); do kill $p; done",
    "ps -ax -o pid,command | grep x.sh | while read p c; do kill -TERM \"$p\"; done",
    "trap 'pkill -f \"claude-failover.sh\" 2>/dev/null' EXIT; bash x.sh",
    "eval pkill -f x.sh",
    'eval "pkill -f x.sh"',
    "nice -n 10 pkill -f x.sh",
    "timeout 5 pkill -f x.sh",
    "kill -9 -1",
    "kill -9 -1 2>/dev/null",
    "kill -- -1",
])
def test_a_kill_by_name_is_refused_with_the_way_that_works(command):
    code, said = ask(command)
    assert code == 2, command
    assert "P=$!" in said


@pytest.mark.parametrize("command", [
    "bash x.sh & P=$!; sleep 2; kill $P; wait $P",
    'sleep 60 & PID=$!\nsleep 1\nkill -TERM "$PID" 2>/dev/null; pgrep -f x.sh',
    "sleep 60 & kill $!",
    "sleep 60 & kill %1",
    "kill 4711; ps -p 4711",
    "ps aux | grep x.sh; kill 4711",
    "kill -0 4711",
    "kill -1 4711",
    "bash x.sh & P=$!; trap 'kill $P' EXIT; pgrep x",
    "set -m; bash x.sh & P=$!; kill -TERM -$P; pgrep x",
    'grep -rn "pkill" q-system | head',
    "grep -n 'killall\\|pgrep' x.sh",
    "git log --grep=pkill",
    "pgrep -fl x.sh",
    "ps aux | grep claude",
    "python3 -m pytest q-system/.q-system/tests/test_kill_switch.py",
])
def test_its_own_process_and_plain_reading_stay_allowed(command):
    assert ask(command) == (0, ""), command


# ASK-7973. The CLI ends a command after 90 seconds, but not what the command left behind: with
# the limit at 5 seconds `sleep 20 &` ran its full 20 (probed 2026-12-23).
@pytest.mark.parametrize("command", [
    "bash x.sh > $TMPDIR/out 2>&1 &",
    "python3 -m pytest -q t.py > out.txt 2>&1 & echo started",
    "(bash x.sh > out 2>&1 &)",
    "bash x.sh &\nsleep 80; tail out",
    "nohup bash x.sh > out",
    "setsid bash x.sh",
    "bash x.sh & disown",
    "bash x.sh & P=$!; echo $P",
    "bash a.sh & P=$!; kill $P; bash b.sh &",
])
def test_a_command_that_leaves_a_process_is_refused_with_the_limit(command):
    code, said = ask(command)
    assert code == 2, command
    assert "90 seconds" in said


@pytest.mark.parametrize("command", [
    "bash x.sh && echo ok",
    "bash x.sh > out 2>&1; tail out",
    "bash x.sh &> out",
    "bash x.sh &>> out",
    "bash x.sh |& tail",
    "echo a >&2",
    "grep -n 'a & b' x.py",
    'grep -n "a & b" x.py',
    "echo a \\& b",
    "cat > x.py <<'E'\nprint(5 & 3)  # don't\nE\npython3 x.py",
    "cat > x.py <<-\"END\"\nx = a & b\n\tEND\npython3 x.py",
    "echo $((5 & 3))",
    "ls  # this & that",
    "bash x.sh & bash y.sh & wait",
    "for i in 1 2; do bash x.sh & done; wait",
    'bash x.sh & P=$!; sleep 3; kill "$P"',
    "bash x.sh & P=$!; trap 'kill $P' EXIT; sleep 3",
    "grep -rn nohup q-system",
])
def test_an_ampersand_that_leaves_nothing_behind_stays_allowed(command):
    assert ask(command) == (0, ""), command


def test_what_cannot_be_read_is_refused():
    r = subprocess.run(["python3", str(HOME / "scripts" / "reviewer-process-guard.py")],
                       input="not json", capture_output=True, text=True, timeout=30)
    assert r.returncode == 2


def test_a_missing_guard_is_said_when_the_review_starts(tmp_path):
    lib = HOME / "scripts" / "review-lean-lib.sh"
    for folder, warned in ((HOME / "scripts", False), (tmp_path, True)):
        r = subprocess.run(["bash", "-c", '. "$0"; review_lean_args "$1"', str(lib), str(folder)],
                           capture_output=True, text=True, timeout=30,
                           env={k: v for k, v in os.environ.items() if k != "KIPI_REVIEW_LEAN"})
        assert r.returncode == 0
        assert ("reviewer-process-guard.py is missing" in r.stderr) is warned
