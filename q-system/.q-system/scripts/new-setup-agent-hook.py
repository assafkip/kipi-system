#!/usr/bin/env python3
"""PreToolUse hook on Agent: no ticket or PR work starts in a repo on the old setup (ASK-6893).

Founder 2026-12-11: "Putting it in a memory note is a waste of time. Find a way
to make sure this actually happens." A spawn whose prompt names a ticket (ASK-n)
or a PR is checked with new-setup-gate.sh against the session's repo; exit 2
refuses with the FAILing pieces. Any other spawn, and a repo outside the fleet,
passes. Exit-code contract: 0 allow, 2 block (stderr is shown to the model).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

TICKET = re.compile(r"\bASK-\d+\b|\bPR\s*#?\d+\b|\bpull request\b|/pull/\d+", re.I)
GATE = Path(__file__).resolve().parent / "new-setup-gate.sh"


def main() -> int:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0  # not a hook payload this script can read; other hooks own malformed input
    if data.get("tool_name") not in ("Agent", "Task"):
        return 0
    prompt = str((data.get("tool_input") or {}).get("prompt") or "")
    if not TICKET.search(prompt):
        return 0
    cwd = data.get("cwd") or os.getcwd()
    r = subprocess.run(["bash", str(GATE), "agent", cwd], capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
