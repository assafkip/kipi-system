#!/usr/bin/env python3
"""triage-liveness.py -- fail when the alert-triage pass wrote 0 decisions on a non-empty queue (ASK-3816).

WHY A SECOND READER OF THE SAME ROW. heartbeat.py check (GitHub Actions, ASK-3947)
already reads this job's row and opens a `heartbeat-red` issue after 2 starved runs.
On 2026-12-11 that issue (#1025) had been open 4 days with starved_streak 6 and
queue 587, and nobody had acted on it: the alarm fired into a GitHub issue that no
Sana run reads. This check is the Mac-side half the ticket asks for. It fails on ONE
starved pass, not two, and it files through slack-notify.sh, the path that lands
as a Linear ticket for Sana. It does not replace the GitHub reader: that one still
pages when this Mac is off (agent-brief-constraints rule 10, keep both).

THE ROW IS READ, NEVER REDEFINED. heartbeat.py owns the row's shape and is_starved
(done == 0 while in > 0, queue > 0, or the run errored). This file loads both, so
the two readers can never disagree about what "starved" means.

RED WHEN
  * starved: the latest pass is_starved.
  * stale: the latest row is older than STALE_H. A pass that never ran wrote no
    row, and "no new row" must not read as "the last row was fine".
  * missing: no ledger, or no readable row.

EXIT 0 alive, or red and filed under --apply; 1 red and not filed (or no --apply);
2 usage (--apply under pytest). --apply files one line per red run through
slack-notify.sh naming the job, its consumer and the row.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import pathlib
import subprocess
import sys
from datetime import datetime, timezone

HERE = pathlib.Path(__file__).resolve().parent
JOB = "linear-alert-triage"
LABEL = "com.kipi.linear-alert-triage"
CONSUMER = f"linear-alert-triage.py ({LABEL})"
# The pass runs 02:30 local and this check 03:30, so last night's row is about 1h
# old here (24 live rows: written 10:30 to 10:51Z). 26h, the first cut, let a
# skipped night's 25h-old row read alive: the exact case the stale arm exists for
# (PR #1091 review r1, major 4). 12h still allows a late, slept-through run.
STALE_H = 12


def _heartbeat():
    spec = importlib.util.spec_from_file_location("heartbeat_for_liveness",
                                                  HERE / "heartbeat.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _now() -> datetime:
    fixed = os.environ.get("KIPI_LIVENESS_NOW")
    if fixed:
        return datetime.fromisoformat(fixed.replace("Z", "+00:00"))
    return datetime.now(timezone.utc)


def verdict(hb, ledger: pathlib.Path, now: datetime) -> tuple:
    """(kind, row). kind is "alive", "starved", "stale" or "missing"."""
    row = hb._last_row(ledger)
    if not row:
        return "missing", None
    try:
        at = datetime.fromisoformat(str(row["at"]).replace("Z", "+00:00"))
        n_in, n_done = int(row.get("in") or 0), int(row.get("done") or 0)
    except (KeyError, TypeError, ValueError):
        return "missing", row
    if (now - at).total_seconds() > STALE_H * 3600:
        return "stale", row
    if hb.is_starved(n_in, n_done, row.get("error"), row.get("queue")):
        return "starved", row
    return "alive", row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="file through slack-notify.sh")
    args = ap.parse_args(argv)
    if args.apply and os.environ.get("PYTEST_CURRENT_TEST"):
        print("triage-liveness: --apply refused under pytest", file=sys.stderr)
        return 2
    hb = _heartbeat()
    ledger = hb.default_state_dir() / f"{JOB}.jsonl"
    kind, row = verdict(hb, ledger, _now())
    print(f"triage-liveness: {kind} ({ledger}) row={row}")
    if kind == "alive":
        return 0
    # PAUSED ON PURPOSE (ASK-592). A job recorded in launchd-paused.txt is stopped by
    # a decision, so its quiet row is not an outage. Before this, every pass filed
    # here (ASK-7069) for a job stopped on purpose. The ledger is read through
    # heartbeat.paused_labels, the fleet's one reader; a job not recorded still files.
    if LABEL in hb.paused_labels():
        print(f"triage-liveness: {LABEL} is paused on purpose "
              "(~/.config/kipi/launchd-paused.txt); not filed")
        return 0
    if args.apply:
        msg = (f"triage-liveness (ASK-3816): {JOB} is {kind}. Consumer: {CONSUMER}. "
               f"Last row: {row}. A pass that writes 0 decisions on a non-empty queue is "
               f"an outage, not a quiet night.")
        env = dict(os.environ, KIPI_NOTIFY_LABEL="triage-liveness")
        rc = subprocess.run(["bash", str(HERE / "slack-notify.sh"), msg], env=env).returncode
        # Filed is handed: exit 0, as stall-check and stall-sweep do, so the launchd
        # watchdogs do not file "job failing" for a job that worked (PR #1091 r1,
        # major 1). Not filed (any rc but 0, 3 = no key included) stays non-zero.
        if rc == 0:
            return 0
        print(f"  notify FAILED rc {rc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
