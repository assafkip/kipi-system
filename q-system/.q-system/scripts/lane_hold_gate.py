#!/usr/bin/env python3
"""lane_hold_gate.py: Stop and SubagentStop hook. A lane does not stop with an open PR and no reason.

An agent that ends its turn while its lane mark drives an open PR, with no hold and nothing
running, leaves a PR that looks owned and is not (ASK-3962: night of 2026-12-23). It is told so,
by name, with the three ways out. After REFUSALS_MAX it gives way: the agent may have a reason
this file cannot see, and a hook that never lets go is a stuck session.

FAILS OPEN. A record, a PR or an event that cannot be read ends the turn: pr-owner.py still finds
the PR within the hour once the agent's mark is over.

Exit 0 = end the turn. Exit 2 = keep it open; stderr is the reason the agent gets.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REFUSALS_MAX = 3


def lane_mark():
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location("lane_mark_for_gate", os.path.join(here, "lane-mark.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def my_marks(lm, session: str, agent: str) -> list:
    """(ticket, mark) for every live mark this agent made that waits for nothing."""
    now, out = datetime.now(timezone.utc), []
    for f in sorted(Path(lm.lanes_dir()).glob("*.json")):
        try:
            if session not in f.read_text(encoding="utf-8"):
                continue
        except OSError:
            continue
        for m in lm.owner_module().marks(lm.read_file(str(f))):
            who = m.get("owner") or {}
            if ((who.get("session"), who.get("agent") or "") == (session, agent) and lm.is_live(m, now)
                    and (m.get("woken") or not m.get("holds"))):
                out.append((f.stem, m))
    return out


def something_runs(event: dict, agent: str) -> bool:
    """Does a job or an agent of this caller still run?

    THE LIST IS THE WHOLE SESSION'S, AND IT NAMES THE STOPPING AGENT ITSELF (measured
    2026-12-24). Read as it is, it let every subagent through. So an agent's own task is one
    whose id its own transcript holds, and is not the agent.
    """
    ids = [str(t.get("id") or "") for t in event.get("background_tasks") or [] if isinstance(t, dict)]
    if not agent:
        return bool(ids)
    ids = [i for i in ids if i and i != agent]
    if not ids:
        return False
    try:
        with open(str(event.get("agent_transcript_path") or ""), encoding="utf-8", errors="replace") as fh:
            return any(i in line for line in fh for i in ids)
    except OSError:
        return True


def open_pr(mark: dict) -> str:
    """owner/repo#N when the mark's PR is open now, else "". An unread PR is not known to be open."""
    m = re.match(r"^(?:(?:([\w.-]+)/)?([\w.-]+)#)?(\d+)$", str(mark.get("pr") or ""))
    if not m:
        return ""
    where = ["-R", f"{m.group(1) or 'assafkip'}/{m.group(2)}"] if m.group(2) else []
    tree = str(mark.get("worktree") or "")
    try:
        p = subprocess.run(["gh", "pr", "view", m.group(3), *where, "--json", "state,url", "-q", '.state + " " + .url'],
                           capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
                           cwd=tree if not where and os.path.isdir(tree) else None)
    except (OSError, subprocess.SubprocessError):
        return ""
    state, _, url = p.stdout.strip().partition(" ")
    return url if p.returncode == 0 and state == "OPEN" else ""


def refused_before(lm, key: str) -> int:
    """How often this stop was refused already; this one is counted."""
    path = Path(lm.lanes_dir(), "gate", key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        n = int(path.read_text()) if path.exists() else 0
        path.write_text(str(n + 1))
        return n
    except (OSError, ValueError):
        return REFUSALS_MAX


def main() -> int:
    try:
        event = json.load(sys.stdin)
        session, agent = str(event.get("session_id") or ""), str(event.get("agent_id") or "")
    except (ValueError, AttributeError):
        return 0
    if not session or something_runs(event, agent):
        return 0
    lm = lane_mark()
    for issue, mark in my_marks(lm, session, agent):
        url = open_pr(mark)
        if not url or refused_before(lm, re.sub(r"[^\w.-]", "_", f"{issue}.{session}.{agent}.{mark.get('since')}")) >= REFUSALS_MAX:
            continue
        print(f"lane_hold_gate.py: you hold {issue} and its PR {url} is open, but nothing of yours runs and no hold says "
              "what you wait for. Do one of these:\n"
              "1. Go on with the PR.\n"
              f"2. It waits for something: lane-mark.py hold {issue} --on <owner/repo#N, 'owner/repo#N deployed', ASK-n or "
              "'after YYYY-MM-DD HH:MM'> --next \"<your first step then>\". You are woken when it is done.\n"
              f"3. You are finished with it: lane-mark.py end {issue}. pr-owner.py takes the PR at its next hourly run.",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
