#!/usr/bin/env python3
"""Red/green for session-habit-guards.py, run as Claude Code runs it: a
subprocess with the hook JSON on stdin and, for Stop, a real JSONL transcript.

Holds three memory notes, one test group each:
  feedback_never_message_reviewer_sessions  -> reviewer-message
  feedback_test_budget_option_1             -> capgate-bare
  feedback_times_in_pacific                 -> utc-in-reply

Run: python3 test_session_habit_guards.py   (exit 0 = all pass), or under pytest.
Every transcript is written to a fresh temp dir; nothing reads live state.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).with_name("session-habit-guards.py")


def run(payload):
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    p = subprocess.run([sys.executable, str(HOOK)], input=raw,
                       capture_output=True, text=True, timeout=30)
    return p.returncode, p.stderr


def pre(tool, inp):
    return run({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": inp})


def stop(final_text, active=False):
    d = tempfile.mkdtemp()
    tr = Path(d) / "t.jsonl"
    rows = [{"type": "user", "message": {"content": "status?"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": final_text}]}}]
    tr.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return run({"hook_event_name": "Stop", "transcript_path": str(tr), "stop_hook_active": active})


# ------------------------------------------- feedback_never_message_reviewer_sessions
def test_reviewer_session_message_is_refused():
    for to in ("assafkip-kipi-system-pr-308-0f", "assafkip-chief-pr-12-a1",
               "x [/Users/u/.config/kipi/review-trees/kipi-system-pr-5]"):
        rc, err = pre("SendMessage", {"to": to, "message": "fleet sync done"})
        assert rc == 2, (to, err)
        assert "owns the PR" in err


def test_peer_session_message_passes():
    for to in ("kipi-system-55", "main", "sana-lane-f1", "consulting"):
        rc, err = pre("SendMessage", {"to": to, "message": "fyi"})
        assert rc == 0, (to, err)


# ------------------------------------------------------- feedback_test_budget_option_1
def test_bare_capability_gate_is_refused():
    for cmd in ("python3 q-system/.q-system/scripts/capability-gate.py",
                "cd /r && python3 q-system/.q-system/scripts/capability-gate.py 2>&1 | tail",
                "python3 capability-gate.py; echo done",
                "timeout 300 python3 \"$S/capability-gate.py\"\n",
                # PR #1244 review r1: the real full sweep, spelled with its root flag.
                "python3 q-system/.q-system/scripts/capability-gate.py --repo-root .",
                "./capability-gate.py --repo-root /r"):
        rc, err = pre("Bash", {"command": cmd})
        assert rc == 2, (cmd, err)
        assert "--check-only" in err


def test_flagged_or_declared_capability_gate_passes():
    for cmd in ("python3 q-system/.q-system/scripts/capability-gate.py --check-only",
                "python3 capability-gate.py --check-only | tail -3",
                "python3 capability-gate.py  # capgate-full: pre-release floor for the sync",
                "git grep -n capability-gate.py -- docs/",
                "python3 capability-gate.py --repo-root . --diff-base origin/main",
                "python3 capability-gate.py --only plugins/x/test_y.py",
                # PR #1244 review r1: 798 of 804 real matches were reads like these.
                "sed -n 1,40p q-system/.q-system/scripts/capability-gate.py",
                "grep -n add_argument q-system/.q-system/scripts/capability-gate.py",
                "wc -l q-system/.q-system/scripts/capability-gate.py",
                "git show origin/main:q-system/.q-system/scripts/capability-gate.py | head",
                "cat capability-gate.py",
                "ls q-system/.q-system/scripts/"):
        rc, err = pre("Bash", {"command": cmd})
        assert rc == 0, (cmd, err)


# ---------------------------------------------------------- feedback_times_in_pacific
def test_utc_clock_time_in_a_reply_is_sent_back():
    for text in ("Merged at 05:08 UTC, next run at 06:00Z.",
                 "The job last ran 2026-12-16T05:05:43Z and passed.",
                 "ETA 14:30 GMT."):
        rc, err = stop(text)
        assert rc == 2, (text, err)
        assert "Pacific" in err


def test_pt_times_and_quoted_logs_pass():
    for text in ("Merged at 9:08 PM PT.",
                 "Log line: `2026-12-16T05:05:43Z refuse ASK-1`",
                 "```\n05:05Z job ok\n```\nAll green, 9:05 PM PT.",
                 "No times here."):
        rc, err = stop(text)
        assert rc == 0, (text, err)


def test_stop_sends_back_at_most_once():
    rc, _ = stop("Merged at 05:08 UTC.", active=True)
    assert rc == 0


def test_other_tools_and_malformed_input_pass():
    assert pre("Read", {"file_path": "/tmp/capability-gate.py"})[0] == 0
    for raw in ("", "nope", "[]", json.dumps({"tool_name": "Bash", "tool_input": "x"})):
        assert run(raw)[0] == 0, raw


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
    print(f"ok: {n} tests")
