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
Linear reads as open (state type not completed, canceled or duplicate).

LAST TOUCH = the newest of: the ticket's creation, a state change (history entry with
a toState), a comment, a linked attachment (a PR link is an attachment). Label edits
and description edits do not count: they are not someone working it.

ONCE PER STALL, THEN ESCALATE (ASK-7757). The record is
~/.local/state/kipi/critical-stall/alerted.json, and this job is its only writer. It is
written only after alert-to-linear.py exits 0, so a failed filing is retried on the
next run. A ticket keeps its row while it stays stalled; the next run that still sees
it stalled raises it to Urgent once (escalations.jsonl beside it) instead of filing
again. alert-to-linear.py dedupes on a fingerprint that drops digits, so the message
carries the ticket TITLE: two different critical tickets are two tickets.

stall-check.py calls escalate() and open_alert() here too: this is the one
escalation path for a repeated finding, not a second channel.

A FIXTURE BOARD NEVER READS THE LIVE GATE: under a KIPI_LINEAR_API_URL with no
KIPI_FOCUS_GATE, no gate is read (the same rule linear-worker.sh keeps).

Exit codes:
  0  ok (nothing stalled, or every stalled ticket was filed or escalated)
  1  stalled tickets found, without --apply (each printed)
  6  an alert or an escalation failed (the others still attempted)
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
CLOSED_STATE_TYPES = ("completed", "canceled", "duplicate")
OPEN_EXCLUDE = list(CLOSED_STATE_TYPES)
_STATE_FILTER = "state:{type:{nin:[" + ",".join(
    f'"{s}"' for s in CLOSED_STATE_TYPES) + "]}}"

Q = """query($n:[Float!],$a:String){issues(first:50,after:$a,filter:{
 team:{key:{eq:"ASK"}},number:{in:$n},__STATE_FILTER__}){
 nodes{identifier title createdAt description state{type} labels{nodes{name}}
   history(first:100){nodes{createdAt toState{id}}}
   comments(first:100){nodes{createdAt}}
   attachments(first:100){nodes{createdAt updatedAt}}}
 pageInfo{hasNextPage endCursor}}}""".replace("__STATE_FILTER__", _STATE_FILTER)


Q_TAIL = """query($n:[Float!],$a:String){issues(first:50,after:$a,filter:{
 team:{key:{eq:"ASK"}},number:{in:$n},__STATE_FILTER__}){
 nodes{identifier
   comments(last:100){nodes{createdAt}}}
 pageInfo{hasNextPage endCursor}}}""".replace("__STATE_FILTER__", _STATE_FILTER)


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
        if ((n.get("state") or {}).get("type") or "").lower() in OPEN_EXCLUDE:
            continue
        lt = last_touch(n)
        if lt is None:
            continue
        idle = (now - lt).total_seconds() / 60
        if idle >= STALL_MINUTES:
            out.append({"id": n["identifier"], "title": n.get("title") or "",
                        "idle_min": int(idle), "description": n.get("description") or "",
                        "labels": {l.get("name") for l in (n.get("labels") or {}).get("nodes") or []}})
    return out


def _issue_pages(ls, query: str, nums: list) -> list:
    nodes, after = [], None
    while True:
        page = ls.graphql(query, {"n": nums, "a": after})["issues"]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return nodes
        after = page["pageInfo"]["endCursor"]


def read_board(ids: list) -> list:
    ls = _load("linear_sync", HERE / "linear-sync.py")
    nums = [float(i.split("-", 1)[1]) for i in ids]
    nodes = _issue_pages(ls, Q, nums)
    # last_touch needs the newest comment, and a connection's newest item is at
    # one end whichever way the API pages it. Read the other end too: a ticket
    # with over 100 comments must not hide its newest one on an unread page.
    tails = {n["identifier"]: n for n in _issue_pages(ls, Q_TAIL, nums)}
    for n in nodes:
        tail = tails.get(n["identifier"])
        if not tail:
            continue
        have = (n.get("comments") or {}).get("nodes") or []
        more = (tail.get("comments") or {}).get("nodes") or []
        n["comments"] = {"nodes": have + more}
    return nodes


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


# ---------------------------------------------------------------------------
# ESCALATION: a repeat changes state, it never adds a counter (ASK-7757)
# ---------------------------------------------------------------------------
# THE SCAR (rca-chief-and-queue-circling-2026-12-21, reason W2). stall-check wrote 246
# "repeat #N (counted)" lines and this job wrote "already filed today" 1,490 times
# against 4 filings. Each detector saw the same open finding again and again, and its
# only act was a ticket in the queue whose worker was the thing failing. A second
# sighting of an OPEN finding now escalates once, through this path, the one the
# worker already ranks first (pick_order_key) and this job already watches hourly:
#   critical  the open alert ticket joins kipi-system's critical list (focus_add.py,
#             the list's one writer), so the worker takes it first on plan billing
#             and this job watches it every hour.
#   urgent    a critical ticket that is STILL stalled after its alert gets Linear
#             priority Urgent, which puts it ahead of every other critical ticket.
# No new channel: the founder is not paged, and no second ticket is filed.
# escalations.jsonl is append-only and escalate() is its only writer. One row per
# (ticket, action): the row is the audit that a repeat was acted on, and its
# presence is what makes a third sighting quiet.
ESCALATION_PROJECT = "kipi-system"
URGENT_MUTATION = ("mutation($id:String!){issueUpdate(id:$id,input:{priority:1})"
                   "{success}}")


def escalations_path() -> pathlib.Path:
    return state_path().parent / "escalations.jsonl"


def load_escalated() -> set:
    """{(ticket, action)} already done. A torn line is skipped, never fatal."""
    out = set()
    try:
        lines = escalations_path().read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            row = json.loads(line)
            out.add((row["ticket"], row["action"]))
        except (ValueError, KeyError, TypeError):
            continue
    return out


def focus_add_path() -> str:
    """focus_add.py, the critical list's one writer. Under a fixture Linear URL with
    no explicit KIPI_FOCUS_ADD there is none: a test never writes the live gate."""
    if os.environ.get("KIPI_FOCUS_ADD"):
        return os.environ["KIPI_FOCUS_ADD"]
    if os.environ.get("KIPI_LINEAR_API_URL") or os.environ.get("PYTEST_CURRENT_TEST"):
        return ""
    return os.path.expanduser("~/.config/kipi/focus-gate/focus_add.py")


def _make_critical(ticket: str, why: str) -> int:
    tool = focus_add_path()
    if not tool:
        return 2
    return subprocess.run([sys.executable, tool, ESCALATION_PROJECT, ticket, why],
                          capture_output=True, text=True).returncode


def _make_urgent(ticket: str) -> int:
    try:
        ls = _load("ls_for_escalate", HERE / "linear-sync.py")
        res = ls.graphql(URGENT_MUTATION, {"id": ticket}) or {}
        return 0 if (res.get("issueUpdate") or {}).get("success") else 1
    except Exception:  # noqa: BLE001 - a failed raise is retried next run, not fatal
        return 1


ACTIONS = {"critical": lambda t, why: _make_critical(t, why),
           "urgent": lambda t, why: _make_urgent(t)}


def escalate(ticket: str, action: str, source: str, why: str) -> str:
    """'escalated', 'already' or 'failed'. The row is written only after the act
    succeeded, so a failed act is tried again on the next sighting."""
    if (ticket, action) in load_escalated():
        return "already"
    if ACTIONS[action](ticket, why) != 0:
        return "failed"
    record_escalation(ticket, action, source, why)
    return "escalated"


def record_escalation(ticket: str, action: str, source: str, why: str) -> None:
    """Append one audit row. The only writer of escalations.jsonl."""
    path = escalations_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"at": now_utc().strftime("%Y-%m-%dT%H:%M:%SZ"), "ticket": ticket,
           "action": action, "source": source, "why": why}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")


# ---------------------------------------------------------------------------
# HAND-OFF TO THE FLEET (ASK-7836)
# ---------------------------------------------------------------------------
# THE SCAR. 2026-12-21: 85 critical tickets were stalled, every one alerted and
# every one raised to Urgent, and none moved. The alert went to a queue nobody
# was draining, and the Urgent raise changed nothing the worker reads: ready() in
# linear-worker.sh takes only owner:sana tickets with a Definition of Ready, and
# none of the 85 had the label. ASK-7808 sat idle 8 hours. So a stall now also
# makes the ticket one the worker WILL take; pick_order_key already ranks a
# critical ticket first, so making it eligible is the whole fix.
#
# Idempotent on the ticket's own state, not on a once-row: a ticket that already
# has owner:sana and a DoR is not written, and one whose label someone removed is
# handed off again on the next stall. Each write is one escalations.jsonl row.
#
# NOT TOUCHED: a ticket a live lane holds (an interactive session is on it, and
# two writers on one branch is ASK-4095's scar), and a ticket labelled owner:assaf
# (a founder routing; relabelling it would overrule him, and the worker skips it).
# No comment is posted: a comment counts as a touch in last_touch(), so it would
# hide the stall it reports.
FLEET_LABEL = "owner:sana"
FOUNDER_LABEL = "owner:assaf"
DOR_MARK = "Definition of Ready"  # the substring linear-worker.sh ready() tests
DESC_UPDATE = ("mutation($id:String!,$input:IssueUpdateInput!){issueUpdate(id:$id,"
               "input:$input){success}}")


def live_lane_ids(now: datetime) -> set:
    """Tickets an interactive lane holds now, through lane-mark.py's own reader
    (live_lanes, the function lanes.state is derived from), so "live" has one
    definition. No lanes dir means no lanes. Any other failure raises: the caller
    then hands off nothing, because a lane it cannot see may be live."""
    lm = _load("lane_mark_for_stall", HERE / "lane-mark.py")
    try:
        return {issue for issue, _pr, _wt in lm.live_lanes(now)}
    except FileNotFoundError:
        return set()


def dor_stub(row: dict) -> str:
    return ("\n\n## Definition of Ready\n\n"
            f"> Stub written by critical-stall-alarm.py (ASK-7836): this critical ticket was idle "
            f"{row['idle_min']} min with no Definition of Ready, so it went to the fleet. "
            "The description above is the spec.\n\n"
            f"- **Outcome:** {row['title']}\n"
            "- **Files:** unknown\n"
            "- **Check:** the acceptance the description states; where it names none, the "
            "worker's recon pass writes one before any edit.\n"
            "- **Not doing:** anything the description does not ask for.\n")


def hand_to_fleet(row: dict, lanes: set) -> str:
    """'handed', 'ready', 'lane-held', 'founder' or 'failed'."""
    if row["id"] in lanes:
        return "lane-held"
    if FOUNDER_LABEL in row["labels"]:
        return "founder"
    has_dor = DOR_MARK in row["description"]
    if FLEET_LABEL in row["labels"] and has_dor:
        return "ready"
    ls = _load("ls_for_handoff", HERE / "linear-sync.py")
    done = []
    try:
        # DoR BEFORE the label: a ticket the worker sees as owner:sana with no DoR
        # is held "no-dor" (linear-worker.sh), which costs a dispatch pass.
        if not has_dor:
            res = ls.graphql(DESC_UPDATE, {"id": row["id"], "input": {
                "description": row["description"] + dor_stub(row)}}) or {}
            if not (res.get("issueUpdate") or {}).get("success"):
                return "failed"
            done.append("dor-stub")
        if FLEET_LABEL not in row["labels"]:
            # cmd_label is linear-sync's label writer: read-modify-write of the full
            # labelIds set, so no existing label is dropped, and it checks the result.
            if ls.cmd_label(argparse.Namespace(issue=row["id"], name=FLEET_LABEL)) != 0:
                return "failed"
            done.append(FLEET_LABEL)
    except Exception:  # noqa: BLE001 - a failed hand-off is retried on the next run
        return "failed"
    record_escalation(row["id"], "fleet", "critical-stall",
                      f"idle {row['idle_min']} min; added {', '.join(done)} so the worker "
                      "takes it first (pick_order_key)")
    return "handed"


def open_alert(message: str, label: str) -> str:
    """The identifier of the OPEN ticket alert-to-linear already holds for this exact
    message shape, or "". Read through alert-to-linear's own fingerprint(), state
    file and ticket_is_open(), so "the same finding" and "still open" each have one
    definition (its dedupe). slack-notify.sh prefixes "[label] ", so the shape is
    computed on that. Any failed read returns "": the caller then files as before,
    and a lost escalation never swallows a filing."""
    state_dir = os.environ.get("KIPI_ALERT_STATE_DIR", "")
    if not state_dir and (os.environ.get("PYTEST_CURRENT_TEST")
                          or os.environ.get("KIPI_LINEAR_API_URL")):
        return ""  # a test or a fixture board never reads the live alert state
    try:
        a2l = _load("a2l_for_escalate", HERE / "alert-to-linear.py")
        fp = a2l.fingerprint(f"[{label}] {message}")
        state_dir = state_dir or a2l._state_dir()
        with open(os.path.join(state_dir, f"{fp}.json"), encoding="utf-8") as fh:
            prior = json.load(fh)
        ident = prior.get("identifier") or ""
        if not ident:
            return ""
        ls = _load("ls_for_open_alert", HERE / "linear-sync.py")
        issue = (ls.graphql(a2l.ISSUE_STATE_QUERY,
                            {"id": prior.get("issue_id") or ident}) or {}).get("issue") or {}
        if a2l.ticket_is_open(issue):
            return issue.get("identifier") or ident
    except Exception:  # noqa: BLE001 - see docstring: fall through to filing
        return ""
    return ""


def file_alert(row: dict) -> int:
    msg = (f"critical-stall (ASK-7452): critical ticket {row['id']} \"{row['title']}\" has had "
           f"no state change, comment or linked PR for {row['idle_min']} min. Work it now in "
           f"the session or start its fleet run.")
    env = dict(os.environ, KIPI_NOTIFY_LABEL="critical-stall")
    return subprocess.run([sys.executable, str(HERE / "alert-to-linear.py"), msg],
                          env=env).returncode


def lane_holds(apply: bool) -> int:
    """Paused lanes first (ASK-3962): this job is the one that runs every 15 minutes."""
    try:
        return _load("lane_holds_for_stall", HERE / "lane_holds.py").run(apply)
    except Exception as exc:  # noqa: BLE001 - never stop the stall check for it, never read it as clean
        print(f"lane-holds: INCOMPLETE, it crashed: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        return 9


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--apply", action="store_true", help="file one alert per stalled ticket")
    args = p.parse_args(argv)
    held = lane_holds(args.apply)
    return stall_check(args) or held


def stall_check(args) -> int:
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
        if args.apply and load_record(state_path()):
            save_record(state_path(), {})  # every stall moved: a new one files fresh
        print(f"critical-stall: {len(ids)} critical ticket(s), none idle {STALL_MINUTES}+ min")
        return 0
    for r in rows:
        print(f"  STALLED {r['id']} idle {r['idle_min']} min: {r['title']}")
    if not args.apply:
        return 1
    day = now.astimezone().date().isoformat()
    path = state_path()
    # A ticket keeps its row while it stays stalled, across days (ASK-7757). The old
    # record was one day long, so every morning re-filed the same stalled ticket and
    # alert-to-linear counted a repeat. A ticket that moved drops its row, so a NEW
    # stall later is a new filing, not an escalation of the old one.
    try:
        lanes = live_lane_ids(now)
        lanes_ok = True
    except Exception as exc:  # noqa: BLE001 - unseen lanes: hand off nothing this run
        print(f"critical-stall: lanes unreadable, no hand-off this run: {str(exc)[:200]}",
              file=sys.stderr)
        lanes, lanes_ok = set(), False
    live = {r["id"] for r in rows}
    rec = {k: v for k, v in load_record(path).items() if k in live}
    save_record(path, rec)
    # Unseen lanes are a FAILED run, not a quiet one (PR #1338 review r1, major):
    # counted as 0 failed, a broken lanes reader disabled every hand-off while the
    # job kept exiting 0, the same silence that let 85 stalls sit.
    failed = 0 if lanes_ok else 1
    tally = {"filed": 0, "escalated": 0, "already": 0}
    fleet = {"handed": 0, "ready": 0, "lane-held": 0, "founder": 0}
    for r in rows:
        if lanes_ok:
            got = hand_to_fleet(r, lanes)
            if got == "failed":
                failed += 1
                print(f"  {r['id']}: hand-off to the fleet FAILED", file=sys.stderr)
            else:
                fleet[got] += 1
                if got == "handed":
                    print(f"  {r['id']}: HANDED to the fleet (owner:sana, DoR), idle {r['idle_min']} min")
        if r["id"] in rec:
            # Second sighting of a filed stall: the alert did not move it. Raise it.
            got = escalate(r["id"], "urgent", "critical-stall",
                           f"critical ticket still idle {r['idle_min']} min after its "
                           f"critical-stall alert on {rec[r['id']]}")
            if got == "failed":
                failed += 1
                print(f"  {r['id']}: escalation FAILED", file=sys.stderr)
                continue
            tally[got] += 1
            if got == "escalated":
                print(f"  {r['id']}: ESCALATED priority Urgent (filed {rec[r['id']]}, still idle)")
            continue
        rc = file_alert(r)
        if rc == 0:
            rec[r["id"]] = day
            save_record(path, rec)
            tally["filed"] += 1
        else:
            failed += 1
            print(f"  {r['id']}: alert FAILED rc {rc}", file=sys.stderr)
    # ONE summary line, not one line per held ticket: the per-ticket "already filed
    # today" line was 1,490 lines of a counter.
    print(f"critical-stall: {len(rows)} stalled, {tally['filed']} filed, "
          f"{tally['escalated']} escalated now, {tally['already']} escalated earlier, "
          f"{fleet['handed']} handed to the fleet, {fleet['lane-held']} lane-held, "
          f"{fleet['founder']} founder-routed, {failed} failed")
    return 6 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
