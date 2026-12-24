#!/usr/bin/env python3
"""A split does not complete a ticket that has another open PR (ASK-7786).

Scar, 2026-12-24: the split of ASK-7444 set the ticket to completed for one PR, and the
worker closed its other open PR #1638 as finished work.

RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("tcl_harness_split", HERE / "test_cap_ladder.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)
ANSWER = T.RCA + "DECISION: SPLIT\nSUBTICKET: part one :: one works\nSUBTICKET: part two :: two works\n"
DONE = {"op": "state", "issue": "ASK-1", "type": "completed"}
FAILS: list = []


def check(name: str, ok: bool, detail=None) -> None:
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        FAILS.append(name)
        print("      ", str(detail)[-900:])


def split(others: list, gh_fails: bool = False):
    td, env = T.decision_world([ANSWER])
    w = Path(env["W"]) / "gh-world.json"
    d = json.loads(w.read_text())
    d["o/r"] += [{"number": n, "headRefName": b, "headRefOid": str(n % 10) * 40, "title": t, "baseRefName": "main",
                  "url": f"https://github.com/o/r/pull/{n}", "state": "OPEN"} for n, b, t in others]
    w.write_text(json.dumps(d))
    if gh_fails:      # only the question this rule asks fails; every other call answers
        shim = Path(env["W"]) / "bin/gh-shim"
        shim.write_text("import subprocess, sys\n"
                        "if 'number,headRefName,title' in sys.argv: sys.exit(1)\n"
                        f"sys.exit(subprocess.run({env['CAP_LADDER_GH'].split()!r} + sys.argv[1:]).returncode)\n")
        env["CAP_LADDER_GH"] = f"{sys.executable} {shim}"
    out = T.ladder(env, "--apply")
    writes, sync, closed = T.writes(env), T.log(env, "sync"), [c for c in T.log(env, "gh") if c[:2] == ["pr", "close"]]
    td.cleanup()
    return out, writes, sync, closed


def main() -> int:
    out, w, sync, _ = split([(77, "sana/ask-1-second", "second part (ASK-1)")])
    check("a second open PR on a lane branch: children filed, the ticket is not completed",
          sum(x["op"] == "create" for x in w) == 2 and DONE not in w, (w, out))
    check("the ticket's comment names the PR that is still open",
          any(c[0] == "progress" and "o/r#77 still open" in c[2] for c in sync), sync)
    out, w, _, _ = split([(78, "topic-x", "second part (ASK-1)")])
    check("a second open PR by its title counts as well", DONE not in w, (w, out))
    out, w, _, _ = split([(79, "sana/ask-2", "other ticket (ASK-2)")])
    check("another ticket's PR does not count: completed as before", DONE in w, (w, out))
    out, w, _, closed = split([], gh_fails=True)
    check("GitHub does not answer: nothing filed, completed or closed, the next run retries",
          not any(x["op"] in ("create", "state") for x in w) and not closed and "next run retries" in out, (w, closed, out))
    print(("PASS" if not FAILS else "FAIL") + f": {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
