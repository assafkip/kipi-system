#!/usr/bin/env python3
"""ASK-7150: a token the founder mints in his own terminal survives other sessions' sweeps.

THE SCAR. 2026-12-16 15:19 to 15:21 UTC, three approvals were granted and each command was
denied again seconds later with the same hash. rule-gate.jsonl shows agent_tokens() removed
each token 0.85s, 4s and 1s after the grant, after a Bash, a null-tool and a Read
PostToolUse. The sweep treats every token newer than the session's last PreToolUse as an
agent's, so any session with a call in flight swept the founder's grant.

WHAT STAYS PROTECTED. An unmarked token, or one whose mark is not the founder's, created
inside the window is still removed: the negative cases below hold that, so the fix cannot be
"stop sweeping".

Runs the gate as the hook does (JSON on stdin) with HOME set to the sandbox from
test_rule_gate_tree_scope.py, so the store under test is the sandbox's, never the live one.
"""
import json
import os
import subprocess
import sys
import time

from test_rule_gate_tree_scope import sb, tok  # noqa: F401  (sb is a pytest fixture)

H1 = "a" * 64
H2 = "b" * 64
H3 = "c" * 64


def call(sb, event, session, tool="Read"):
    payload = {"hook_event_name": event, "tool_name": tool,
               "tool_input": {"file_path": "/dev/null"}, "cwd": sb.home, "session_id": session}
    r = subprocess.run([sys.executable, sb.gate], input=json.dumps(payload), capture_output=True,
                       text=True, env=sb.env, cwd=sb.home, timeout=120)
    assert r.returncode == 0, f"gate exited {r.returncode}: {r.stderr}"
    return r.stdout


def store(sb):
    d = sb.h(".claude", "approvals")
    os.makedirs(d, exist_ok=True)
    return d


def put(path, text):
    with open(path, "w") as fh:
        fh.write(text)


def test_a_founder_marked_token_survives_another_sessions_sweep(sb):
    d = store(sb)
    session = f"ask-7150-{tok()}"
    call(sb, "PreToolUse", session)       # a call in flight in some other session
    time.sleep(0.05)
    put(os.path.join(d, H1 + ".founder"), f"founder-shell {int(time.time())}\n")
    put(os.path.join(d, H1 + ".token"), str(int(time.time()) + 300))
    out = call(sb, "PostToolUse", session)
    assert os.path.exists(os.path.join(d, H1 + ".token")), f"the founder's token was swept:\n{out}"
    assert os.path.exists(os.path.join(d, H1 + ".founder")), "the founder's mark was swept"


def test_an_unmarked_token_made_inside_the_call_is_still_removed(sb):
    d = store(sb)
    session = f"ask-7150-{tok()}"
    call(sb, "PreToolUse", session)
    put(os.path.join(d, H2 + ".token"), str(int(time.time()) + 300))
    out = call(sb, "PostToolUse", session)
    assert not os.path.exists(os.path.join(d, H2 + ".token")), "an agent-made token survived"
    assert "approval token created during this tool call was removed" in out


def test_a_mark_that_is_not_the_founders_does_not_save_the_token(sb):
    d = store(sb)
    session = f"ask-7150-{tok()}"
    call(sb, "PreToolUse", session)
    put(os.path.join(d, H3 + ".founder"), "agent\n")
    put(os.path.join(d, H3 + ".token"), str(int(time.time()) + 300))
    call(sb, "PostToolUse", session)
    assert not os.path.exists(os.path.join(d, H3 + ".token")), "a wrong mark saved the token"
    assert not os.path.exists(os.path.join(d, H3 + ".founder")), "a wrong mark was kept"


def test_another_hashs_mark_does_not_save_the_token(sb):
    d = store(sb)
    session = f"ask-7150-{tok()}"
    call(sb, "PreToolUse", session)
    put(os.path.join(d, H1 + ".founder"), "founder-shell 1\n")
    put(os.path.join(d, H2 + ".token"), str(int(time.time()) + 300))
    call(sb, "PostToolUse", session)
    assert not os.path.exists(os.path.join(d, H2 + ".token")), "one hash's mark saved another token"
