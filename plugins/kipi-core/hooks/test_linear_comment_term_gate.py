#!/usr/bin/env python3
"""Self-test for linear-comment-term-gate.py (ASK-7002). Runs the hook the way
Claude Code does: a subprocess, hook JSON on stdin, a fixture HOME holding the
token list and registry. Synthetic terms only; nothing reads the real ~/.config.

Run: python3 test_linear_comment_term_gate.py   (exit 0 = all pass)
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).with_name("linear-comment-term-gate.py")
# AGAINST_GUARD=<other guard.py> is the negative self-test: against the pre-ASK-7002
# guard the REGRESSION case must FAIL.
GUARD = Path(os.environ.get("AGAINST_GUARD") or (
    Path(__file__).resolve().parents[3] / "q-system/.q-system/scripts/client-name-guard.py"))
CLIENT, DEAL = "Zorptech", "dara-velnik"
fails = []


def home_fixture(tmp, armed=True):
    home = Path(tmp) / "home"
    kipi = home / ".config" / "kipi"
    kipi.mkdir(parents=True)
    if armed:
        (kipi / "client-tokens").write_text(f"{CLIENT}\n")
    (home / "clients.json").write_text(json.dumps({"clients": [
        {"slug": DEAL, "last_touch": "2026-12-01", "contacts": []}]}))
    (kipi / "private-terms.json").write_text(json.dumps({
        "exclude": [], "json_sources": [{"path": "~/clients.json", "records": "clients"}]}))
    return home


def run(home, body, tool="mcp__linear__save_comment", guard=GUARD):
    env = dict(os.environ, HOME=str(home), KIPI_CLIENT_NAME_GUARD=str(guard))
    p = subprocess.run([sys.executable, "-I", str(HOOK)], capture_output=True, text=True,
                       input=json.dumps({"tool_name": tool,
                                         "tool_input": {"issueId": "ASK-1", "body": body}}),
                       env=env)
    return p.returncode, p.stderr


def check(name, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))
    if not ok:
        fails.append(name)


with tempfile.TemporaryDirectory() as tmp:
    home = home_fixture(tmp)
    rc, err = run(home, f"Fixed the gap for {DEAL}.")
    check("REGRESSION: a deal slug in a Linear comment is BLOCKED (exit 2)", rc == 2, f"rc={rc}")
    rc, err = run(home, f"Spoke with {CLIENT} today.")
    check("an already-listed client is BLOCKED", rc == 2, f"rc={rc}")
    rc, err = run(home, "Fixed the guard; the gate holds and tests pass.")
    check("ordinary words pass", rc == 0, f"rc={rc} {err.strip()}")
    rc, err = run(home, f"Deal note for {DEAL}.\nclient-name-guard-skip: deal work\n")
    check("the column-0 trailer bypasses", rc == 0, f"rc={rc}")
    rc, err = run(home, f"About {DEAL}.", tool="mcp__linear__save_issue")
    check("other tools are not this hook's business", rc == 0, f"rc={rc}")
    rc, err = run(home, f"About {DEAL}.", tool="mcp__claude_ai_Linear__save_comment")
    check("the claude.ai Linear connector is covered too", rc == 2, f"rc={rc}")
    rc, err = run(home, f"About {DEAL}.", guard=Path(tmp) / "missing.py")
    check("a missing guard allows with a note, never a crash",
          rc == 0 and "no guard" in err and "Traceback" not in err, f"rc={rc}")
with tempfile.TemporaryDirectory() as tmp:
    rc, err = run(home_fixture(tmp, armed=False), f"About {DEAL}.")
    check("no token list on this machine => allow", rc == 0, f"rc={rc}")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
