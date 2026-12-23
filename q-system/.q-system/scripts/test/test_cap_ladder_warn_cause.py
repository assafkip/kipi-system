#!/usr/bin/env python3
"""worker_refusal_scan takes the refusing check from the WARN itself (ASK-7555).

The worker's tee'd log is agent transcript plus a few structured lines. A 🥊 in
prose 52,004 lines above a refusal is not that refusal's cause: the WARN names
it as "(commit refused by <check>; see <log>)". A WARN naming another worker
log is a test fixture and is not counted.

Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_warn_cause.py
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(os.environ.get("CAP_LADDER_TEST_ROOT") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("cap_ladder_warn_cause", SCRIPTS / "cap-ladder.py")
ladder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ladder)

FAILS: list = []


def check(name: str, ok: bool, detail="") -> None:
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f"\n       {str(detail)[:600]}"))
    if not ok:
        FAILS.append(name)


def main() -> int:
    at = datetime(2026, 12, 22, 13, 0, 0, tzinfo=timezone.utc)
    with tempfile.TemporaryDirectory() as td:
        log = Path(td) / "linear-worker.log"
        fixture_log = Path(td) / "fixture-worker.log"
        lines = ["🥊 linear-identity: an old 🥊 in agent prose, not this refusal"]
        lines += [f"   {i}: ordinary transcript prose and source, no refusal summary" for i in range(52_003)]
        lines.append("2026-12-22T12:11:03Z WARN: ASK-7490: the commit of the runner's edits was refused "
                     f"(commit refused by client-names-msg; see {log}); uncommitted edits await "
                     "closeout in /tmp/w/ask-7490")
        lines.append("2026-12-22T07:13:35Z WARN: ASK-811: the commit of the runner's edits was refused "
                     f"(commit refused by linear-identity; see {fixture_log}); uncommitted edits "
                     "await closeout in /tmp/w/ask-811")
        log.write_text("\n".join(lines) + "\n")
        causes, counts, _ = ladder.worker_refusal_scan(log, at=at)
        check("the WARN's own named check is the cause, not a 🥊 52,004 lines above it",
              causes.get("ASK-7490") == "client-names-msg", causes)
        check("a WARN naming another worker log is not a production refusal",
              "ASK-811" not in causes and "ASK-811" not in counts, (causes, counts))
        check("the one real refusal is counted once", counts == {"ASK-7490": 1}, counts)
    with tempfile.TemporaryDirectory() as td:
        log = Path(td) / "linear-worker.log"
        lines = []
        for n, issue in enumerate(("ASK-1", "ASK-2", "ASK-3")):
            lines.append(f"2026-12-22T12:{10 + n:02d}:03Z WARN: {issue}: the commit of the runner's "
                         f"edits was refused (commit refused by client-names-msg; see {log}); "
                         f"uncommitted edits await closeout in /tmp/w/{issue.lower()}")
        log.write_text("\n".join(lines) + "\n")
        causes, counts, _ = ladder.worker_refusal_scan(log, at=at)
        check("three WARNs with no 🥊 between them each keep the check they name",
              causes == {"ASK-1": "client-names-msg", "ASK-2": "client-names-msg",
                         "ASK-3": "client-names-msg"}
              and counts == {"ASK-1": 1, "ASK-2": 1, "ASK-3": 1}, (causes, counts))
    with tempfile.TemporaryDirectory() as td:
        log = Path(td) / "linear-worker.log"
        log.write_text("🥊 verify: refusing the commit\n"
                       "2026-12-22T12:11:03Z WARN: ASK-1: the commit of the runner's edits was refused "
                       f"(see {log}); edits left in /tmp/w/ask-1\n")
        causes, _, _ = ladder.worker_refusal_scan(log, at=at)
        check("control: a WARN from before the reason line falls back to the local 🥊 summary",
              causes.get("ASK-1") == "verify", causes)
    print(f"\n{'FAIL' if FAILS else 'PASS'}: {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())