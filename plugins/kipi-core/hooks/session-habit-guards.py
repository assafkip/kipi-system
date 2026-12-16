#!/usr/bin/env python3
"""session-habit-guards: three founder rulings that lived only in memory notes.

One file, three checks, chosen by the hook event and tool. Each check holds one
memory note and names it, so the note's held_by points at a check that runs:

  reviewer-message  (PreToolUse SendMessage)   note feedback_never_message_reviewer_sessions
      A session named like `<owner>-<repo>-pr-308-0f` is pr-review-agent.sh's
      `claude -p` reviewer, not a peer. 2026-09-05 a peer message became its
      final output, the run posted UNSTATED and the PR lost a review round.

  capgate-bare      (PreToolUse Bash)          note feedback_test_budget_option_1
      `capability-gate.py` with no flag runs every in-scope test artifact. Inside
      an issue that is the full sweep the founder ruled out four times (2026-09-19
      twice, again that night, 2026-12-08). `--check-only` answers the
      registration question. A real need for the full run says so in the
      command: `capgate-full: <why>`.

  utc-in-reply      (Stop)                     note feedback_times_in_pacific
      Founder 2026-11-23: "I'm in Pacific time, not Zulu time." A final reply
      that gives a clock time in UTC/Z/GMT outside a code span or quote is sent
      back once to be rewritten in PT. Logs and tickets keep UTC; they are not
      replies.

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
# Judged per command segment, and only when the segment RUNS the script (first word,
# or after an interpreter/timeout/env prefix). PR #1244 review r1: a regex on the
# name alone refused 798 of 804 real calls, which were reads (sed, grep, git show),
# while the real sweep spelled `--repo-root .` passed. Scoping flags are the gate's own.
CAPGATE_NAME = "capability-gate.py"
CAPGATE_SCOPED = ("--check-only", "--diff-base", "--only")
SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|\n]")
RUNNER = re.compile(r"^(?:.*/)?(?:python[\d.]*|uv|exec|timeout|env|nice|time|command)$")
CAPGATE_BYPASS = re.compile(r"capgate-full:\s*\S.{9,}")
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


def _runs_unscoped_capgate(segment: str) -> bool:
    words = segment.replace('"', " ").replace("'", " ").split()
    for i, w in enumerate(words):
        if not w.endswith(CAPGATE_NAME):
            continue
        before = [b for b in words[:i] if "=" not in b and not re.fullmatch(r"\d+[smh]?|-\S+", b)]
        if all(RUNNER.match(b) for b in before):
            return not any(a.startswith(CAPGATE_SCOPED) for a in words[i + 1:])
    return False


def capgate_bare(inp: dict) -> str:
    cmd = str(inp.get("command") or "")
    if CAPGATE_BYPASS.search(cmd):
        return ""
    if any(_runs_unscoped_capgate(s) for s in SEGMENT_SPLIT.split(cmd)):
        return ("session-habit-guards: refused a bare capability-gate.py run. With no "
                "flag it runs every in-scope test artifact, the full sweep the founder "
                "ruled out inside an issue (feedback_test_budget_option_1). Use "
                "`capability-gate.py --check-only` for registration. If the full run is "
                "really needed, put `capgate-full: <why>` in the command.")
    return ""


def _last_assistant_text(path: str) -> str:
    text = ""
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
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
        return ""
    return text


def utc_in_reply(payload: dict) -> str:
    if payload.get("stop_hook_active"):
        return ""
    text = _last_assistant_text(str(payload.get("transcript_path") or ""))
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
    elif tool == "Bash":
        why = capgate_bare(inp)
    else:
        why = ""
    if not why:
        return 0
    print(why, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
