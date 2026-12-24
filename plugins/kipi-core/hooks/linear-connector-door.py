#!/usr/bin/env python3
"""PreToolUse on Linear connector tools: run the ticket gate where the project does not.

The gate is q-system/.q-system/scripts/exec_ticket_gate.py --hook. The kipi projects wire
it in their own settings. A repo with settings of its own (chief), a worktree cut before
the connector's rename, and a session with no project folder do not (ASK-6861).

An installed plugin is a cache with no q-system beside it (PR #1129), so the gate is read
from the checkout that follows main. A machine without that checkout has no gate to run.
When the project's settings already send this tool to the gate, this hook does nothing:
one call is judged once (sp-700047ff, six lints that each ran twice).
"""
import json
import os
import re
import subprocess
import sys

GATE = os.path.expanduser(
    "~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/exec_ticket_gate.py")


def project_runs_it(tool):
    path = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR") or "/nonexistent", ".claude", "settings.json")
    try:
        with open(path, encoding="utf-8") as fh:
            groups = json.load(fh)["hooks"]["PreToolUse"]
        return any(re.fullmatch(g.get("matcher") or ".*", tool) for g in groups
                   if any("exec_ticket_gate.py" in h.get("command", "") for h in g["hooks"]))
    except (OSError, ValueError, KeyError, TypeError, re.error):
        return False


def main():
    raw = sys.stdin.read()
    try:
        tool = str(json.loads(raw).get("tool_name") or "")
    except (ValueError, AttributeError):
        return 0
    if not os.path.isfile(GATE) or project_runs_it(tool):
        return 0
    return subprocess.run([sys.executable, "-I", GATE, "--hook"], input=raw, text=True).returncode


if __name__ == "__main__":
    sys.exit(main())
