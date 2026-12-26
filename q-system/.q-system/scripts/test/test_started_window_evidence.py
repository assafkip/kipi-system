#!/usr/bin/env python3
"""The started window ends on evidence: the fleet's own start, or an ended lane (ASK-7444).

Every fixture below is copied from a live record of 2026-12-22, not invented:
- the worker log line at 2026-12-22T08:09:17Z, "worker: started ticket(s) held, not
  re-picked: ASK-7551 (started 23.9h ago, inside the 24h window a lane gets before
  the worker may take it); ASK-7444 (started 9.9h ago, ...); ASK-7322 (started 9.4h
  ago, ...); ASK-3678 (started 2.1h ago, ...)", which gives the start stamps;
- dispatch.log lines "<ts> dispatched ASK-n (confirmed running)";
- ~/.config/kipi/linear-worker-attempts.json rows (trimmed to the keys the rule reads);
- ~/.config/kipi/lanes/ASK-3678.json, a session lane that ended at 06:40:10Z;
- review-redrive.py's refusal of ASK-7444 PR #1409: "a lane is on it (no fleet run on
  record, started 7.9h ago, inside the 24h lane window)", its marker ended 05:13Z.

NO NETWORK, NO LIVE PATH: graphql is replaced; every state dir, lanes dir and dispatch
log is a temp dir. KIPI_TEST_SCRIPTS points the loads at another copy of the scripts
(the red run against origin/main uses it).

Run: python3 q-system/.q-system/scripts/test/test_started_window_evidence.py
"""
import atexit
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.environ.get("KIPI_TEST_SCRIPTS") or os.path.join(HERE, "..")
NOW = datetime(2026, 12, 22, 8, 9, 17, tzinfo=timezone.utc)
FAILS = []


def check(cond, name, got=""):
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"\n       got: {got!r}"))
    if not cond:
        FAILS.append(name)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(hours):
    return NOW - timedelta(hours=hours)


ROOT = tempfile.mkdtemp(prefix="started-window-")
# Every fixture dir is made under ROOT, so one removal at exit cleans the run;
# atexit fires on the sys.exit below too. Before this, each run left its ROOT
# behind (44 started-window-* dirs in TMPDIR on 2026-12-22, ASK-7444).
atexit.register(shutil.rmtree, ROOT, True)
LANES = os.path.join(ROOT, "lanes")
os.makedirs(LANES)
os.environ["KIPI_LANES_DIR"] = LANES
os.environ.pop("KIPI_DISPATCH_LOG", None)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def no_prs(query, variables=None):
    return {"issue": {"attachments": {"nodes": []}, "updatedAt": "2026-12-21T00:00:00Z"}}


LS = load("ls_window", os.path.join(SCRIPTS, "linear-sync.py"))
LS.graphql = no_prs


def state(ledger, dispatch_lines):
    d = tempfile.mkdtemp(dir=ROOT)
    os.makedirs(os.path.join(d, "worktrees"))
    with open(os.path.join(d, "linear-worker-attempts.json"), "w") as fh:
        json.dump(ledger, fh)
    with open(os.path.join(d, "dispatch.log"), "w") as fh:
        fh.write("".join(line + "\n" for line in dispatch_lines))
    return d


def marker(ident, record):
    path = os.path.join(LANES, f"{ident}.json")
    if record is None:
        if os.path.exists(path):
            os.remove(path)
        return
    with open(path, "w") as fh:
        json.dump(record, fh)


def ticket(ident, started_hours):
    return {"id": ident, "identifier": ident, "state": {"type": "started"},
            "startedAt": iso(ago(started_hours)), "updatedAt": iso(ago(started_hours))}


ROW_7551 = {"rounds": 3, "drift_rounds": 1, "last_drift": "2026-12-21T08:52:30Z"}
ROW_7564 = {"rounds": 3, "review_rework_pr1428_2616012f500c": True}
ROW_3678 = {"rounds": 3}
# ASK-7444's real row: review flags and the WIP release's last/why, no count, no rounds.
ROW_7444 = {"review_rework_pr1388_6dea3e5a0d4b": True, "last": "2026-12-22T02:26:24Z",
            "why": "Resume from branch sana/ask-7444-caps-started-window at 6dea3e5a0d4b."}
REAL_3678_MARKER = {"issue": "ASK-3678", "agent": "session-sana", "since": "2026-12-22T06:00:27Z",
                    "pr": "-", "worktree": "/x", "until": "2026-12-22T06:40:10Z",
                    "ended": "2026-12-22T06:40:10Z"}
ENDED_7444_MARKER = {"issue": "ASK-7444", "agent": "session-sana", "since": "2026-12-21T22:10:00Z",
                     "pr": "-", "worktree": "/x", "until": "2026-12-22T05:13:00Z",
                     "ended": "2026-12-22T05:13:00Z"}

print("== worker pick: started_hold_reason")
sd = state({"ASK-7551": ROW_7551}, ["2026-12-21T08:52:20Z dispatched ASK-7551 (confirmed running)",
                                    "2026-12-21T22:24:47Z dispatched ASK-7551 (confirmed running)"])
got = LS.started_hold_reason(ticket("ASK-7551", 23.9), NOW, sd)
check(got == "", "ASK-7551: a fleet run 9.7h after its last dispatch, no claim, no PR, is released", got)

sd = state({"ASK-7564": ROW_7564}, ["2026-12-22T07:18:16Z dispatched ASK-7564 (confirmed running)",
                                    "2026-12-22T07:42:20Z dispatched ASK-7564 (confirmed running)"])
got = LS.started_hold_reason(ticket("ASK-7564", 0.3), NOW, sd)
check("the fleet started it" in got, "ASK-7564: 0.4h after its dispatch the run guard holds it", got)

sd = state({"ASK-7551": ROW_7551}, [iso(ago(1.5)) + " dispatched ASK-7551 (confirmed running)"])
got = LS.started_hold_reason(ticket("ASK-7551", 23.9), NOW, sd)
check("the fleet started it 1.5h ago" in got, "a dispatch newer than the start restarts the run guard", got)

marker("ASK-7444", ENDED_7444_MARKER)
sd = state({"ASK-7444": ROW_7444}, [])
got = LS.started_hold_reason(ticket("ASK-7444", 9.9), NOW, sd)
check(got == "", "ASK-7444: a lane start whose marker ended after it is released", got)

marker("ASK-7444", dict(ENDED_7444_MARKER, until=iso(ago(10.5)), ended=iso(ago(10.5))))
got = LS.started_hold_reason(ticket("ASK-7444", 4.9), NOW, sd)
check("inside the 6h window" in got, "a marker that ended BEFORE the start leaves the window on", got)

marker("ASK-7444", dict(ENDED_7444_MARKER, until=iso(NOW + timedelta(hours=6))) | {"ended": None})
got = LS.started_hold_reason(ticket("ASK-7444", 9.9), NOW, sd)
check("lane marker" in got, "a live marker holds a ticket with a ledger row", got)
marker("ASK-7444", None)

got = LS.started_hold_reason(ticket("ASK-7444", 4.9), NOW, sd)
check("inside the 6h window" in got and "ends on" in got, "no marker and no fleet start: the window holds and says what ends it", got)
# The day clock is gone (2026-12-22): ASK-7494 sat 22.5h in it with no mark, claim or run.
got = LS.started_hold_reason(ticket("ASK-7444", 9.9), NOW, sd)
check(got == "", "no marker, no fleet start, 9.9h old and quiet: released, not held to 24h", got)
got = LS.started_hold_reason(dict(ticket("ASK-7444", 9.9), updatedAt=iso(ago(1))), NOW, sd)
check("updated 1.0h ago" in got, "an unmarked lane that touched the ticket an hour ago still holds it", got)

marker("ASK-3678", REAL_3678_MARKER)
sd = state({"ASK-3678": ROW_3678}, ["2026-12-21T01:19:50Z dispatched ASK-3678 (confirmed running)"])
got = LS.started_hold_reason(ticket("ASK-3678", 2.15), NOW, sd)
check(got == "", "ASK-3678: fleet-run ticket, its lane ended 06:40Z, 2.15h after the start: released", got)
marker("ASK-3678", None)

sd = state({"ASK-3678": {"review_rework_pr1_abc": True}},
           ["2026-12-21T01:19:50Z dispatched ASK-3678 (confirmed running)"])
got = LS.started_hold_reason(ticket("ASK-3678", 2.15), NOW, sd)
check("inside the 6h window" in got,
      "a dispatch 29h before the start, no fleet run, no marker: the start is not the fleet's", got)

sd = state({"ASK-7551": ROW_7551}, [])
got = LS.started_hold_reason(ticket("ASK-7551", 5.9), NOW, sd)
check("inside the 6h window" in got, "a ledger row with no dispatch at this start is not this start's evidence", got)

# PR #1437 round 1 (major), the reviewer's reproducer: ASK-3678's real row and its
# dispatch 29h before a session lane's start, and no marker. Still the window.
sd = state({"ASK-3678": ROW_3678}, ["2026-12-21T01:19:50Z dispatched ASK-3678 (confirmed running)"])
got = LS.started_hold_reason(ticket("ASK-3678", 2.15), NOW, sd)
check("inside the 6h window" in got, "an old fleet run does not make a later marker-less start the fleet's", got)

sd = state({"ASK-7551": ROW_7551}, [])
got = LS.started_hold_reason(dict(ticket("ASK-7551", 7.9), updatedAt=iso(ago(1))), NOW, sd)
check("updated 1.0h ago" in got,
      "a fleet-run ticket's later unmarked start is held while it is being touched", got)

print("== fail closed")
lonely = tempfile.mkdtemp(dir=ROOT)
with open(os.path.join(SCRIPTS, "linear-sync.py")) as fh:
    src = fh.read()
with open(os.path.join(lonely, "linear-sync.py"), "w") as fh:
    fh.write(src)
LS2 = load("ls_window_lonely", os.path.join(lonely, "linear-sync.py"))
LS2.graphql = no_prs
sd = state({"ASK-7551": ROW_7551}, ["2026-12-21T22:24:47Z dispatched ASK-7551 (confirmed running)"])
got = LS2.started_hold_reason(ticket("ASK-7551", 5.9), NOW, sd)
check("inside the 6h window" in got, "the redrive rule cannot load: the window holds, nothing is released", got)

got = LS.started_hold_reason(ticket("ASK-7551", 23.9), NOW, "")
check("inside the 6h window" in got or "ledger" in got, "no state dir proves no fleet start", got)

print("== the helpers' own contracts (the worker's WIP walk is their next caller)")
marker("ASK-7444", dict(ENDED_7444_MARKER, until=iso(NOW + timedelta(hours=2))) | {"ended": None})
helper = getattr(LS, "lane_ended", None)
got = helper("ASK-7444", ago(9.9), NOW) if helper else "no lane_ended helper"
check(got == "", "lane_ended: a marker still live has not ended", got)
marker("ASK-7444", None)
cwd = os.getcwd()
here = state({"ASK-7551": ROW_7551}, ["2026-12-21T22:24:47Z dispatched ASK-7551 (confirmed running)"])
os.chdir(here)
try:
    helper = getattr(LS, "fleet_started", None)
    got = helper("", "ASK-7551", ago(23.9)) if helper else "no fleet_started helper"
finally:
    os.chdir(cwd)
check(got is None, "fleet_started: no state dir reads nothing, not the working directory's ledger", got)

print("== review-redrive: ci-redrive.py lane_live")
CI = load("ci_window", os.path.join(SCRIPTS, "ci-redrive.py"))
tickets = os.path.join(ROOT, "lane-tickets.json")
with open(tickets, "w") as fh:
    json.dump({"ASK-7444": {"state": "started", "startedAt": iso(ago(7.9))}}, fh)
os.environ["KIPI_LANE_TICKETS"] = tickets
empty_log = os.path.join(ROOT, "empty-dispatch.log")
open(empty_log, "w").close()
os.environ["KIPI_DISPATCH_LOG"] = empty_log
ledger = os.path.join(state({"ASK-7444": ROW_7444}, []), "linear-worker-attempts.json")
marker("ASK-7444", ENDED_7444_MARKER)
got = CI.lane_live("ASK-7444", ledger, now=NOW)
check(got == "", "PR #1409's ticket: an ended lane is not a live lane", got)
marker("ASK-7444", dict(ENDED_7444_MARKER, until=iso(ago(8.5)), ended=iso(ago(8.5))))


def lane_ticket(hours, updated=None):
    with open(tickets, "w") as fh:
        json.dump({"ASK-7444": {"state": "started", "startedAt": iso(ago(hours)),
                                **({"updatedAt": iso(ago(updated))} if updated is not None else {})}}, fh)


lane_ticket(4.9)
got = CI.lane_live("ASK-7444", ledger, now=NOW)
check("inside the 6h lane window" in got, "a marker that ended before the start leaves the redrive window on", got)
marker("ASK-7444", None)
got = CI.lane_live("ASK-7444", ledger, now=NOW)
check("inside the 6h lane window" in got, "no marker: the redrive window holds as before", got)
lane_ticket(7.9, updated=7.9)
got = CI.lane_live("ASK-7444", ledger, now=NOW)
check(got == "", "no marker, 7.9h old and quiet: the redrive is not held to 24h", got)
lane_ticket(7.9, updated=1)
got = CI.lane_live("ASK-7444", ledger, now=NOW)
check("updated 1.0h ago" in got, "no marker, touched an hour ago: no second writer", got)

print(f"\n{'PASS' if not FAILS else 'FAIL'}: {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
