#!/usr/bin/env python3
"""critical-stall-alarm.py -- a critical ticket untouched for an hour files one alert for Sana (ASK-7452).

Founder, 2026-12-19 (voice): "enforces critical tickets out of the fleet, and if they
are in the fleet, that they must go first." The worker now ranks a critical ticket
first (pick_order_key, linear-worker.sh). This job is the other half: it notices a
critical ticket that nobody is moving.

THE SCAR. ASK-7444 went on kipi-system's critical list at about 3:35 PM PT and was
still Todo with no run at 9:07 PM PT. The session did not work it, the worker did not
rank it, and nothing noticed for 5.5 hours.

THE POPULATION. Every ticket on the focus gate's flat critical list
(~/.config/kipi/focus-gate/focus.json "critical", the list focus_add.py writes), kept
only when fleet_door.critical_ticket says it is critical (so "active": false means
nothing is critical here either; the rule lives in one place). Of those, the ones
Linear reads as open (state type not completed or canceled).

LAST TOUCH = the newest of: the ticket's creation, a state change (history entry with
a toState), a comment, a linked attachment (a PR link is an attachment). Label edits
and description edits do not count: they are not someone working it.

ONCE PER TICKET PER DAY (local date). The record is
~/.local/state/kipi/critical-stall/alerted.json, and this job is its only writer. It is
written only after alert-to-linear.py exits 0, so a failed filing is retried on the
next run. alert-to-linear.py dedupes on a fingerprint that drops digits, so the
message carries the ticket TITLE: two different critical tickets are two tickets, the
same one stalled again is a comment on its open alert.

A FIXTURE BOARD NEVER READS THE LIVE GATE: under a KIPI_LINEAR_API_URL with no
KIPI_FOCUS_GATE, no gate is read (the same rule linear-worker.sh keeps).

Exit codes:
  0  ok (nothing stalled, or every stalled ticket was filed / already filed today)
  1  stalled tickets found, without --apply (each printed)
  6  an alert was refused (the others still attempted)
  9  incomplete: the focus gate or the Linear read failed; nothing filed

Usage:
    python3 critical-stall-alarm.py           # report only
    python3 critical-stall-alarm.py --apply   # file one alert per stalled ticket
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
from datetime import datetime, timedelta, timezone

HERE = pathlib.Path(__file__).resolve().parent
STALL_MINUTES = 60
OPEN_EXCLUDE = ["completed", "canceled"]

Q = """query($n:[Float!],$a:String){issues(first:50,after:$a,filter:{
 team:{key:{eq:"ASK"}},number:{in:$n},state:{type:{nin:["completed","canceled"]}}}){
 nodes{identifier title createdAt state{type}
   history(first:100){nodes{createdAt toState{id}}}
   comments(first:100){nodes{createdAt}}
   attachments(first:100){nodes{createdAt updatedAt}}}
 pageInfo{hasNextPage endCursor}}}"""


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def gate_path() -> str:
    if os.environ.get("KIPI_FOCUS_GATE"):
        return os.environ["KIPI_FOCUS_GATE"]
    if os.environ.get("KIPI_LINEAR_API_URL"):
        return ""
    return os.path.expanduser("~/.config/kipi/focus-gate/focus.json")


def state_path() -> pathlib.Path:
    base = os.environ.get("KIPI_CRITICAL_STALL_STATE") or os.path.expanduser(
        "~/.local/state/kipi/critical-stall")
    return pathlib.Path(base) / "alerted.json"


def now_utc() -> datetime:
    raw = os.environ.get("KIPI_CRITICAL_STALL_NOW")
    if raw:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    return datetime.now(timezone.utc)


def critical_ids(path: str) -> list:
    """The gate's flat list, each confirmed by fleet_door.critical_ticket."""
    if not path:
        return []
    # A GATE THAT CANNOT BE READ IS INCOMPLETE, NEVER "NOTHING CRITICAL" (PR #1296
    # review r1, major). Read as an empty list, a damaged gate looked exactly like a
    # healthy run with nothing to watch, and the alarm went quiet with exit 0.
    with open(path, encoding="utf-8") as fh:
        focus = json.load(fh)
    if not isinstance(focus, dict):
        raise ValueError(f"focus gate {path} is not a JSON object")
    door = _load("fleet_door", HERE / "fleet_door.py")
    out = []
    for t in focus.get("critical") or []:
        hit = door.critical_ticket(str(t), path)
        if hit and hit not in out:
            out.append(hit)
    return out


def _ts(raw):
    return datetime.fromisoformat(raw.replace("Z", "+00:00")) if raw else None


def last_touch(node: dict):
    stamps = [_ts(node.get("createdAt"))]
    stamps += [_ts(h.get("createdAt")) for h in (node.get("history") or {}).get("nodes") or []
               if h.get("toState")]
    stamps += [_ts(c.get("createdAt")) for c in (node.get("comments") or {}).get("nodes") or []]
    for a in (node.get("attachments") or {}).get("nodes") or []:
        stamps += [_ts(a.get("createdAt")), _ts(a.get("updatedAt"))]
    stamps = [s for s in stamps if s]
    return max(stamps) if stamps else None


def stalled(nodes: list, now: datetime) -> list:
    out = []
    for n in nodes:
        if ((n.get("state") or {}).get("type") or "") in OPEN_EXCLUDE:
            continue
        lt = last_touch(n)
        if lt is None:
            continue
        idle = (now - lt).total_seconds() / 60
        if idle >= STALL_MINUTES:
            out.append({"id": n["identifier"], "title": n.get("title") or "",
                        "idle_min": int(idle)})
    return out


def read_board(ids: list) -> list:
    ls = _load("linear_sync", HERE / "linear-sync.py")
    nums = [float(i.split("-", 1)[1]) for i in ids]
    nodes, after = [], None
    while True:
        page = ls.graphql(Q, {"n": nums, "a": after})["issues"]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return nodes
        after = page["pageInfo"]["endCursor"]


def load_record(path: pathlib.Path) -> dict:
    try:
        rec = json.loads(path.read_text())
        return rec if isinstance(rec, dict) else {}
    except (OSError, ValueError):
        return {}


def save_record(path: pathlib.Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=1, sort_keys=True))
    os.replace(tmp, path)


def file_alert(row: dict) -> int:
    msg = (f"critical-stall (ASK-7452): critical ticket {row['id']} \"{row['title']}\" has had "
           f"no state change, comment or linked PR for {row['idle_min']} min. Work it now in "
           f"the session or start its fleet run.")
    env = dict(os.environ, KIPI_NOTIFY_LABEL="critical-stall")
    return subprocess.run([sys.executable, str(HERE / "alert-to-linear.py"), msg],
                          env=env).returncode


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--apply", action="store_true", help="file one alert per stalled ticket")
    args = p.parse_args(argv)
    now = now_utc()
    try:
        ids = critical_ids(gate_path())
    except (OSError, ValueError) as exc:
        print(f"critical-stall: INCOMPLETE, focus gate unreadable: {str(exc)[:200]}", file=sys.stderr)
        return 9
    if not ids:
        print("critical-stall: no active critical tickets")
        return 0
    try:
        rows = stalled(read_board(ids), now)
    except Exception as exc:  # noqa: BLE001 - a failed read is incomplete, never clean
        print(f"critical-stall: INCOMPLETE, Linear read failed: {str(exc)[:200]}", file=sys.stderr)
        return 9
    if not rows:
        print(f"critical-stall: {len(ids)} critical ticket(s), none idle {STALL_MINUTES}+ min")
        return 0
    for r in rows:
        print(f"  STALLED {r['id']} idle {r['idle_min']} min: {r['title']}")
    if not args.apply:
        return 1
    day = now.astimezone().date().isoformat()
    path = state_path()
    # Yesterday's rows are dropped so the record stays one day long.
    rec = {k: v for k, v in load_record(path).items() if v == day}
    failed = 0
    for r in rows:
        if rec.get(r["id"]) == day:
            print(f"  {r['id']}: already filed today")
            continue
        rc = file_alert(r)
        if rc == 0:
            rec[r["id"]] = day
            save_record(path, rec)
        else:
            failed += 1
            print(f"  {r['id']}: alert FAILED rc {rc}", file=sys.stderr)
    return 6 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
