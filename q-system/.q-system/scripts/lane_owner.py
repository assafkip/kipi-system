#!/usr/bin/env python3
"""lane_owner.py: which agent stands behind a lane mark, and is it still there (ASK-3962).

WHY. 2026-12-23: the agent on PR 1551 handed back at 6:36 PM PT without `lane-mark.py end`.
Its mark ran to 11:09 PM, so the fleet stayed off a PR nobody was working. Founder, by voice:
"why doesn't the ticket get picked up immediately back? Instead it waits until 11." The time
limit was the only end that did not need the agent to remember something.

THE RULE. A mark counts while the agent that made it is there. linear-sync.py lane_marker(),
the one reader every fleet script uses, asks over() on each read, so there is no sweep to
schedule, no hook to wire and nothing for an agent to call. An agent that is resumed after its
hand-back has its mark back at once, because nothing was written.

WHAT PROVES IT IS GONE. Claude Code's own records, read only:
  finished  the agent's meta.json says "finished": true. The harness sets it at the hand-back
            and clears it when the agent is resumed (measured 2026-12-23: 166 of 166 ended
            agents carry it, 0 of 22 running ones do).
  stopped   its parent's transcript holds a killed/failed/completed notice for it, newer than
            the agent's own last line. An agent resumed after such a notice has newer lines.
  gone      the session process is dead and the transcript has not moved for QUIET_S.

A PAUSED MARK IS NOT OVER. A mark with an open hold (lane-mark.py hold) stays after its agent
handed back: nobody else may start on work that waits. lane_holds.py wakes it when its blockers
are done, and from RETAKE_S after that wake the rules above decide again.

SILENCE IS NOT PROOF. An agent waiting on a long check writes nothing for an hour, so quiet
alone never ends a mark. Any doubt (no owner recorded, a record that cannot be read, a field a
later Claude Code renames) keeps the mark, and its "until" still ends it as before.
"""
from __future__ import annotations   # /usr/bin/python3 is 3.9, and launchd jobs run on it

import glob
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone

QUIET_S = 600          # a dead session's agent: this long with no new line
RETAKE_S = 1800        # a woken lane has this long to be taken again
LOOKBACK_S = 900       # one Bash call may run this long before it reaches lane-mark
_STATUS_RX = re.compile(r"<status>\s*([a-z_]+)")
OVER_STATUSES = ("killed", "failed", "stopped", "completed")


def projects_dir() -> str:
    return os.environ.get("KIPI_CLAUDE_PROJECTS") or os.path.expanduser("~/.claude/projects")


def _ts(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _mtime(path: str) -> datetime:
    return datetime.fromtimestamp(os.path.getmtime(path), timezone.utc)


def pid_started(pid) -> str:
    """The process start time ps gives, "" when it is gone. A pid alone can be reused."""
    try:
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True,
                             text=True, timeout=10, env=dict(os.environ, LC_ALL="C"))
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return "unknown"
    if out.returncode not in (0, 1):
        return "unknown"
    return " ".join(out.stdout.split())


def _starts(path: str, issue: str, at: datetime, op: str) -> datetime | None:
    """When this transcript's agent ran `lane-mark.py <op> <issue>` last before `at`, or None."""
    best = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            # The cheap test first: a main session's transcript is over 100 MB.
            if issue not in line or "lane" not in line or '"tool_use"' not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            when = _ts(row.get("timestamp"))
            if when is None or not at - timedelta(seconds=LOOKBACK_S) <= when <= at + timedelta(seconds=2):
                continue
            for block in (row.get("message") or {}).get("content") or []:
                cmd = str((block.get("input") or {}).get("command") or "") if isinstance(block, dict) else ""
                # Both doors: the script itself, and `kipi lane start`, which calls it.
                if re.search(r"(?:lane-mark(?:\.py)?|kipi\W+lane)\W+" + re.escape(op) + r"\s+" + re.escape(issue) + r"\b", cmd):
                    best = max(best or when, when)
    return best


def find(issue: str, at: datetime, session: str = "", pid="", op: str = "start") -> dict:
    """The agent that marked `issue` at `at`: {"session", "agent", "transcript", ...}, or {}.

    An agent's Bash call is in its transcript before the command runs (measured 2026-12-23), so
    the caller needs no id of its own. The newest matching call wins: two agents that marked one
    ticket within LOOKBACK_S are told apart by time.
    """
    root = projects_dir()
    want = session or "*"
    paths = glob.glob(os.path.join(root, "*", want + ".jsonl"))
    paths += glob.glob(os.path.join(root, "*", want, "subagents", "agent-*.jsonl"))
    best, found = None, ""
    for path in paths:
        try:
            if _mtime(path) < at - timedelta(seconds=LOOKBACK_S):
                continue
            when = _starts(path, issue, at, op)
        except OSError:
            continue
        if when and (best is None or when > best):
            best, found = when, path
    if not found:
        return {}
    name = os.path.basename(found)[:-len(".jsonl")]
    sub = os.path.basename(os.path.dirname(found)) == "subagents"
    out = {"session": os.path.basename(os.path.dirname(os.path.dirname(found))) if sub else name,
           "agent": name[len("agent-"):] if sub else "", "transcript": found}
    if pid:
        out.update(pid=str(pid), pid_started=pid_started(pid))
    return out


def _parent_transcript(transcript: str, meta: dict) -> str:
    folder = os.path.dirname(transcript)
    parent = str(meta.get("parentAgentId") or "")
    if parent:
        return os.path.join(folder, f"agent-{parent}.jsonl")
    return os.path.dirname(folder) + ".jsonl"


def _notice(parent: str, agent: str):
    """(status, when) of the last end notice the parent got for this agent, or None."""
    last = None
    key = f"<task-id>{agent}</task-id>"
    with open(parent, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if key not in line:
                continue
            try:
                when = _ts(json.loads(line).get("timestamp"))
            except (ValueError, AttributeError):
                continue
            m = _STATUS_RX.search(line, line.index(key))
            if when and m and m.group(1) in OVER_STATUSES:
                last = (m.group(1), when)
    return last


def marks(record) -> list:
    """Every mark in one ticket's file, a live one first. Two agents can hold one ticket."""
    if not isinstance(record, dict):
        return []
    return [record] + [m for m in record.get("others") or [] if isinstance(m, dict)]


def session_alive(record: dict) -> str:
    """The session that made this mark while its process runs, else "". Unknown is alive: a wake
    nobody reads costs RETAKE_S, a live lane taken away costs two writers on one branch."""
    owner = record.get("owner") or {}
    started = str(owner.get("pid_started") or "")
    if not owner.get("session") or not started:
        return ""
    seen = pid_started(owner.get("pid"))
    return str(owner["session"]) if seen == started or "unknown" in (started, seen) else ""


def left_after_wake(record: dict, now: datetime) -> bool:
    """Woken RETAKE_S ago or more, and no agent on it: gone, or never on record."""
    woken = _ts(record.get("woken"))
    if woken is None or (now - woken).total_seconds() < RETAKE_S:
        return False
    return not record.get("owner") or over(record, now) is not None


def over(record: dict, now: datetime | None = None):
    """(why, when) once the agent behind this mark is gone, else None. Never raises."""
    owner = record.get("owner") if isinstance(record, dict) else None
    if not isinstance(owner, dict) or not owner.get("transcript"):
        return None
    now = now or datetime.now(timezone.utc)
    if record.get("holds"):
        woken = _ts(record.get("woken"))
        if woken is None or (now - woken).total_seconds() < RETAKE_S:
            return None
    transcript, agent = str(owner["transcript"]), str(owner.get("agent") or "")
    try:
        moved = _mtime(transcript)
        if agent:
            with open(transcript[:-len(".jsonl")] + ".meta.json", encoding="utf-8") as fh:
                meta = json.load(fh)
            if meta.get("finished") is True:
                return f"its agent {agent[:10]} handed back", moved
        if (now - moved).total_seconds() < QUIET_S:
            return None
        started = str(owner.get("pid_started") or "")
        if started and started != "unknown":
            seen = pid_started(owner.get("pid"))
            if seen != "unknown" and seen != started:
                return f"its session {str(owner.get('session'))[:8]} is gone", moved
        if agent:
            note = _notice(_parent_transcript(transcript, meta), agent)
            # 5s: the notice and the agent's last line are written by the same stop.
            if note and note[1] >= moved - timedelta(seconds=5):
                return f"its agent {agent[:10]} was {note[0]}", note[1]
    except (OSError, ValueError, AttributeError):
        return None
    return None
