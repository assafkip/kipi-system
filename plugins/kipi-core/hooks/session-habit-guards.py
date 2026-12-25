#!/usr/bin/env python3
"""session-habit-guards: two founder rulings that lived only in memory notes.

One file, two checks, chosen by the hook event and tool. Each check holds one
memory note and names it, so the note's held_by points at a check that runs:

  reviewer-message  (PreToolUse SendMessage)   note feedback_never_message_reviewer_sessions
      A session named like `<owner>-<repo>-pr-308-0f` is pr-review-agent.sh's
      `claude -p` reviewer, not a peer. 2026-09-05 a peer message became its
      final output, the run posted UNSTATED and the PR lost a review round.

  utc-in-reply      (Stop)                     note feedback_times_in_pacific
      Founder 2026-11-23: "I'm in Pacific time, not Zulu time." A final reply
      that gives a clock time in UTC/Z/GMT outside a code span or quote is sent
      back once to be rewritten in PT. Logs and tickets keep UTC; they are not
      replies. Only a founder-facing session is judged (entrypoint cli or
      claude-desktop, the set ruling_lands_gate.py uses); a headless fleet run's
      final text reaches no founder (PR #1244 review r2).

  A bare capability-gate.py check was dropped from this file after two review
  rounds found the same class (reads of the script refused); the
  feedback_test_budget_option_1 note stays unheld rather than held by a guess.

Exit codes: 2 on a match, with the reason on stderr; 0 otherwise. Malformed
hook input exits 0, so a harness bug cannot stop every tool call. The Stop check
returns 0 when stop_hook_active is set, so it sends a reply back at most once.
Pinned by test_session_habit_guards.py in this directory.
"""
from __future__ import annotations

import json
import re
import sys

REVIEWER_NAME = re.compile(r"-pr-\d+-[0-9a-z]{1,4}\b|review-trees", re.I)
FOUNDER_ENTRYPOINTS = {"cli", "claude-desktop"}
UTC_TIME = re.compile(
    r"\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:Z|UTC|GMT)\b"
    r"|\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?Z\b")
_FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)
_SPAN = re.compile(r"`[^`\n]*`")
_QUOTE = re.compile(r"\"[^\"\n]{1,300}\"|^\s*>.*$", re.M)


def reviewer_message(inp: dict) -> str:
    to = str(inp.get("to") or "")
    if REVIEWER_NAME.search(to):
        return (f"session-habit-guards: refused SendMessage to {to!r}. A name like "
                "<owner>-<repo>-pr-NNN-xx is pr-review-agent.sh's reviewer run; a peer "
                "message becomes its final output and the PR loses a round "
                "(feedback_never_message_reviewer_sessions). Message the session that "
                "owns the PR instead.")
    return ""


def _last_turn(path: str) -> tuple:
    """(final assistant text, entrypoint of the last user prompt or None)."""
    text, entry = "", None
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("type") == "user" and rec.get("entrypoint") is not None:
                    entry = rec.get("entrypoint")
                if rec.get("type") != "assistant":
                    continue
                content = (rec.get("message") or {}).get("content")
                if isinstance(content, str):
                    parts = [content]
                elif isinstance(content, list):
                    parts = [c.get("text", "") for c in content
                             if isinstance(c, dict) and c.get("type") == "text"]
                else:
                    parts = []
                joined = "".join(parts).strip()
                if joined:
                    text = joined
    except OSError:
        return "", None
    return text, entry


def utc_in_reply(payload: dict) -> str:
    if payload.get("stop_hook_active"):
        return ""
    text, entry = _last_turn(str(payload.get("transcript_path") or ""))
    if entry is not None and entry not in FOUNDER_ENTRYPOINTS:
        return ""
    judged = _QUOTE.sub(" ", _SPAN.sub(" ", _FENCE.sub(" ", text)))
    m = UTC_TIME.search(judged)
    if m:
        return (f"session-habit-guards: this reply gives a UTC clock time ({m.group(0)!r}). "
                "The founder reads times in Pacific (feedback_times_in_pacific). Rewrite "
                "it in PT (TZ=America/Los_Angeles date), or put a raw log line in a code span.")
    return ""


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    if not isinstance(payload, dict):
        return 0
    event = str(payload.get("hook_event_name") or "")
    tool = str(payload.get("tool_name") or "")
    inp = payload.get("tool_input")
    inp = inp if isinstance(inp, dict) else {}
    if event == "Stop" or (not tool and "transcript_path" in payload and "stop_hook_active" in payload):
        why = utc_in_reply(payload)
    elif tool == "SendMessage":
        why = reviewer_message(inp)
    else:
        why = ""
    if not why:
        return 0
    print(why, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
