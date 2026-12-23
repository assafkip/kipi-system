#!/usr/bin/env python3
"""queue-throughput-watch.py -- measure what the queue SHIPS, and say which stage stopped it (ASK-7755).

Founder, 2026-12-20: "I keep creating tickets that are supposed to unlock the queue,
and then the queue finds new ways to get stuck." RCA
q-system/output/rca/rca-chief-and-queue-circling-2026-12-21.md, Part 0 step 1.

WHY THIS EXISTS NEXT TO stall-check, stall-sweep, critical-stall AND dispatch-refusals.
Every one of those asks a question about an ITEM: is this PR old, is this critical
ticket untouched, has this repo been refused 12h. None of them reads the pipeline's
OUTPUT. Measured 11-15..12-20: the fleet was paused on credit 11-18..11-27 and
12-06..12-15, and chief was refused on hook parity 11-15..12-05. In those weeks
stall-sweep said GREEN on 43 runs, critical-stall said "already filed today" 1,490
times, and dispatch-refusals' DUE tickets went into the queue of the very worker that
could not enter the repo (RCA root cause 2 and reason W2). Each surface was new
(credit, parity, cap, identity, DoR), so a detector per surface always arrives one
stall late. This job measures the one number every stall moves: worker PRs merged.

WHAT IT MEASURES (one evaluate() for the live run and for the replay, so the replay
proves the code that runs)
  * worker merges in the window: a merged PR whose branch is exactly sana/ask-<n>
    (the name linear-worker.sh line ~3461 and converge.sh give a worker branch) AND
    whose ticket has a "dispatched ASK-<n>" line in dispatch.log before the merge.
    A session lane that reuses the bare name without a dispatch is not counted.
  * per repo: merges in the window, when dispatch last entered it, and since when
    preflight has refused it, with the FAIL check.
  * the dispatcher's own lines in the window, sorted into stages (STAGES below).

RED, and why these rules (yield added 2026-12-21, ASK-7755 reopened)
  * THROUGHPUT: 0 worker merges in the last WINDOW_H (6h, the ticket's bar) while the
    queue is not idle. Idle means the dispatcher said "nothing ready" and dispatched
    nothing and no hard block (credit, cap, environment) was logged. A quiet queue
    with nothing ready is healthy; a quiet queue with a fault pause is the stall.
    A deliberate kill-switch pause is GREEN, like "nothing ready": it is a decision,
    not a stall (dispatch-refusals.py's DELIBERATE set, read per repo). A
    concurrency-cap skip is a named RED stage: live runs at the cap are not output.
    No dispatcher line at all in the window is RED "dispatcher-silent": the
    dispatcher logs every tick, so silence means it is not running.
  * REFUSED: a repo preflight has refused for REFUSED_H (6h) or more on a check that
    is a fault. dispatch-refusals.py's DELIBERATE set (the kill switch) is read from
    that file, not copied, so "a decision, not a fault" has one definition. A
    kill-switched repo is listed under pauses with its age, never RED.
  * YIELD: fewer than YIELD_MIN_PR of the last YIELD_LAST finished runs produced a PR,
    or one fault class hit FAULT_TICKETS different tickets inside FAULT_WINDOW_H.
    Read from converge.sh's terminal lines in linear-worker.log. Scar: GREEN at
    10:57 AM PT 2026-12-21, 2h39m into a build outage where Bedrock refused every
    request (16:18-19:34 UTC). PRs approved before it kept merging, so the merge rule
    saw output while every new run ended "no PR" or "NOT ATTEMPTED".

WHAT IT DOES WITH RED (the act half; the founder is never the next actor)
  One CRITICAL line through slack-notify.sh (Sana's Linear triage) per STATE CHANGE:
  only when a RED item appears that the previous run did not have. A repeat of the
  same state writes a receipt row and files nothing, so there is no "repeat #N"
  counter line (RCA Part 0 step 3). Each line names the stage and the code that
  repairs it (REPAIR below). No repair runs from here: the measured causes have no
  safe unattended repair today. Hook parity is repaired by kipi-update.sh --only,
  a fleet rsync that the destructive-op hook gates for a reason (ASK-1118), and a
  launchd job calling it would step around that gate (ASK-3661). Preflight
  repairing parity itself is RCA step 14.

STATE AND RECEIPTS (this script is the only writer)
  $KIPI_THROUGHPUT_STATE_DIR (default ~/.local/state/kipi/queue-throughput/):
    receipts.jsonl  one row per run: numbers, GREEN/RED, stages, what was filed
    latest.json     the last row, for the orchestrator to read
    state.json      the RED items of the last run (the state-change memory)

Usage:
  queue-throughput-watch.py run [--apply]       live: read logs + gh, print, record
  queue-throughput-watch.py replay --merges F --from ISO --to ISO [--step-h 2]
                                                 replay the dispatch log over a past span
Inputs: KIPI_DISPATCH_LOG (default ~/.config/kipi/dispatch.log), KIPI_WORKER_LOG
(default ~/.config/kipi/linear-worker.log). A live --apply run also merges its verdict
into the queue-depth file (linear-triage-health.py update_depth, the one writer).
Exit: 0 GREEN, 1 RED, 2 usage, 9 incomplete (a read failed; never read as GREEN).
  1 is a declared verdict exit in launchd-verdict-exits.json (ASK-7755 re-review):
  a stall is the watch's answer, not a crash. 9 is deliberately NOT declared (PR #1515
  review): it means the watch could not read its inputs or crashed, so the launchd
  watchdogs must keep surfacing it as a failed job.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timedelta, timezone

HERE = pathlib.Path(__file__).resolve().parent
WINDOW_H = 6.0
REFUSED_H = 6.0
# A refusal run ends when the repo is entered, or when its refusal lines stop for
# REFUSAL_GAP_H. Replay 11-15: chief was refused at 06:26, the daily cap stopped
# pick_list from 07:31 to 15:00, and a 3h gap restarted chief's clock, so RED came
# 15.5h after the first refusal. The cap is gone (ASK-7528), so a long gap is now a
# pause, and a pause is not a pass. dispatch-refusals.py uses 48h for the same reason.
REFUSAL_GAP_H = 12.0
# "Refused NOW" is narrower: pick_list re-tests every refused repo each tick (about
# one a minute when it runs). No refusal line for an hour means it passed, or that
# pick_list is not running, which the global rule already reports.
CURRENT_H = 1.0
# How far back a dispatch can sit before the merge it produced. The longest measured
# ticket-to-merge on the worker path is under 4 days; 14 days leaves room.
DISPATCH_LOOKBACK_D = 14
LOOKBACK_D = 45
# YIELD (ASK-7755). Ten runs is about 40 minutes of fleet work at the 12-21 rate; three
# of ten is under the 35% of runs that ended in a merged PR over the week before.
YIELD_LAST = 10
YIELD_MIN_PR = 3
# Only runs this recent count, so a quiet day does not keep last week's runs as "the
# last 10" and hold a RED nothing can clear.
YIELD_WINDOW_H = 6.0
FAULT_TICKETS = 3
FAULT_WINDOW_H = 1.0
# The REFUSED line and the STOP line converge.sh writes for one refusal land within a
# second of each other: one run, one end.
SAME_RUN_S = 120
NOT_YIELD = ("done-no-pr", "refused", "braked")

EXIT_GREEN, EXIT_RED, EXIT_USAGE, EXIT_INCOMPLETE = 0, 1, 2, 9

LINE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (.*)$")
ENTERING = re.compile(r"^entering (\S+) \((/[^)]*)\)")
REFUSED = re.compile(r"^preflight REFUSED (\S+) \((/[^)]*)\); not entering it -- FAIL ([A-Za-z0-9_-]+):")
# The home repo skips preflight; its only refusal is its kill switch, said this way.
HOME_PAUSED = re.compile(r"^home repo (\S+) \((/[^)]*)\) is paused by \.kipi-no-dispatch")
PACER_PAUSED = re.compile(r"^(\S+) \((/[^)]*)\) is paused by the pacer's usage pause")
DISPATCHED = re.compile(r"^dispatched (ASK-\d+)")
WORKER_BRANCH = re.compile(r"^sana/(ask-\d+)$")

# The dispatcher's own words for each stage, from kipi-dispatch.sh's say() lines.
# HARD stages stop all work; an idle queue never excuses them.
STAGES = [
    ("credit", True, re.compile(r"^API KEYS: every known key's credit read as exhausted|^API BUDGET: spent")),
    ("daily-cap", True, re.compile(r"^DAILY CAP:")),
    ("environment", True, re.compile(r"^worker stopped on an environment failure")),
    ("api-key", True, re.compile(r"^API KEYS: .*-- nothing can run until that is fixed")),
    ("stale-checkout", False, re.compile(r"^STALE:")),
    ("disk-floor", False, re.compile(r"^DISK FLOOR|^disk floor")),
    ("memory-gate", False, re.compile(r"^memory gate")),
    ("kill-switch", False, re.compile(r"^home repo .* is paused by \.kipi-no-dispatch|^\S+ \([^)]*\) is paused by the pacer's usage pause|^preflight REFUSED .*FAIL kill-switch:")),
    ("concurrency-cap", False, re.compile(r"^skip: \d+ converge run\(s\) live, cap \d+")),
]
# A kill switch is a decision, not a stall: dispatch-refusals.py's DELIBERATE set
# says so per repo, and the pacer writes the same .kipi-no-dispatch file. The stage
# is counted and shown, but a window with only this stop is GREEN.
QUIET_STAGES = frozenset({"kill-switch"})
NOTHING_READY = re.compile(r"^nothing ready")
# converge.sh's terminal lines for one run (linear-worker.log).
RUN_END = re.compile(r"^converge\[(ASK-\d+)\] (?:(DONE) exit-\d+: (.*)|(STOP) exit-(\d+): (.*)"
                     r"|ASK-\d+ was (NOT ATTEMPTED|REFUSED)\b(.*))")
REASON = re.compile(r"Reason \[([a-z:-]+)\]")

# Who repairs each stage. Named so the line says who acts, never "someone".
REPAIR = {
    "credit": "spend is outside the fleet: the pause line's own file names the switch; RCA Part 0 step 4 removes dated pauses",
    "daily-cap": "ASK-7528 removed the production cap; a cap line now means a lane still carries one",
    "environment": "linear-worker.sh pages the environment failure itself; read linear-worker.log for the run",
    "api-key": "the dispatcher's API key gate stopped the tick: run fleet_api_key.py probe; the line names the missing key or config",
    "stale-checkout": "com.kipi.checkout-follow fast-forwards the pinned checkout",
    "disk-floor": "com.kipi.disk-janitor frees space",
    "memory-gate": "the dispatcher's memory gate clears when load drops",
    "kill-switch": "a deliberate .kipi-no-dispatch pause (usage pacer or founder hold): it lifts itself or the founder lifts it",
    "concurrency-cap": "live converge runs are at the dispatcher's cap: read linear-worker.log for the live runs; nothing was dispatched this tick",
    "dispatcher-silent": "com.kipi.dispatch is not logging: launchctl print gui/501/com.kipi.dispatch",
    "after-dispatch": "runs were dispatched and nothing merged: stall-check reads the worker's run outcomes (ASK-7556), cap-ladder the capped PRs",
    "yield": "runs end without a PR: the fault:<class> line beside it names the class; linear-worker.log has each run",
    "fault:no-pr": "runs exit with no PR: read the run's linear-worker.log block (a runner refusal reads as rc=0 here)",
    "fault:run-failed": "the runner exited non-zero: the STOP line's Reason in linear-worker.log names the error",
    "fault:commit-refused": "a pre-commit hook refused the runner's commit: the receipt line in linear-worker.log names the hook",
    "fault:no-diff": "runs exit 0 with no change: read the run's block in linear-worker.log",
    "fault:unrecorded": "the worker recorded no reason: read the run's block in linear-worker.log",
    "fault:runner-unavailable": "the build runner is down: linear-worker.sh holds the queue and retries; its HALTED line names the provider error",
    "preflight:hooks": "hook parity: kipi-update.sh --only <repo> (destructive-op gated, ASK-1118); RCA step 14 makes preflight repair it",
}


def parse_ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def deliberate_checks() -> frozenset:
    """dispatch-refusals.py's DELIBERATE set: one definition of 'a decision, not a fault'."""
    spec = importlib.util.spec_from_file_location("dispatch_refusals", HERE / "dispatch-refusals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return frozenset(mod.DELIBERATE)


def read_events(path: str, since: datetime) -> list:
    """(time, text) for every timestamped dispatch.log line at or after `since`.
    Untimestamped lines are subprocess output folded into the log; they carry no time."""
    out = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            m = LINE.match(raw)
            if not m or m.group(1) < iso(since):
                continue
            out.append((parse_ts(m.group(1)), m.group(2).rstrip("\n")))
    return out


def repo_paths(events: list) -> dict:
    """name -> path, from the dispatcher's own entering/refused lines."""
    paths = {}
    for _, text in events:
        m = ENTERING.match(text) or REFUSED.match(text) or HOME_PAUSED.match(text)
        if m:
            paths[m.group(1)] = m.group(2)
    return paths


def home_repo() -> tuple:
    """(name, path) of the checkout this script runs from: the dispatcher's home repo.
    It is never "entered" in the log (dispatch runs there directly), so without this
    the repo with most of the worker's merges would be missing from the count."""
    root = HERE.parents[2]
    return "kipi-system", str(root)


def worker_merges(merges: list, events: list) -> list:
    """Merged PRs the worker produced: bare sana/ask-<n> branch, dispatched before the merge."""
    dispatched = {}
    for t, text in events:
        m = DISPATCHED.match(text)
        if m:
            dispatched.setdefault(m.group(1), []).append(t)
    out = []
    for pr in merges:
        b = WORKER_BRANCH.match(pr.get("branch") or "")
        if not b:
            continue
        ticket = b.group(1).upper()
        at = parse_ts(pr["mergedAt"])
        if any(at - timedelta(days=DISPATCH_LOOKBACK_D) <= d <= at for d in dispatched.get(ticket, [])):
            out.append(dict(pr, ticket=ticket, at=at))
    return out


def classify_end(m) -> str:
    """One run end's class: pr, done-no-pr, refused, or a fault class."""
    if m.group(2):
        return "pr" if re.search(r"\bPR #\d+", m.group(3)) else "done-no-pr"
    if m.group(7) == "NOT ATTEMPTED":
        # converge.sh writes two NOT ATTEMPTED lines. The usage breaker's is a hold by
        # design that files its own ticket (PR #1359 r2 major): not a run, not a fault.
        return "braked" if "usage breaker" in m.group(8) else "runner-unavailable"
    if m.group(7) == "REFUSED":
        return "refused"
    rest = m.group(6)
    r = REASON.search(rest)
    if r:
        return "refused" if r.group(1).startswith("refused") else r.group(1)
    if rest.startswith("no PR on"):
        return "no-pr"
    return f"exit-{m.group(5)}"  # STOP lines with no Reason: cap, no verdict, no change


def read_run_ends(path: str, since: datetime) -> list:
    """Finished runs from linear-worker.log: [{at, ticket, cls}], oldest first.
    The log repeats lines (several writers tee into it), so identical lines count once."""
    out, seen, last = [], set(), {}
    floor = iso(since)
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            if "converge[" not in raw:
                continue
            m = LINE.match(raw)
            if not m or m.group(1) < floor or raw in seen:
                continue
            seen.add(raw)
            e = RUN_END.match(m.group(2))
            if not e:
                continue
            at, ticket = parse_ts(m.group(1)), e.group(1)
            prev = last.get(ticket)
            if prev is not None and (at - prev).total_seconds() <= SAME_RUN_S:
                continue
            last[ticket] = at
            out.append({"at": at, "ticket": ticket, "cls": classify_end(e)})
    return out


def yield_red(ends: list, now: datetime) -> list:
    """The YIELD rules over finished runs up to `now`."""
    red = []
    recent = [e for e in ends if now - timedelta(hours=YIELD_WINDOW_H) < e["at"] <= now]
    # A correct refusal, a verified-already-done ticket and a braked round are not
    # runs that failed to ship (PR #1359 r2 minor), so they are not in the ten.
    last = [e for e in recent if e["cls"] not in NOT_YIELD][-YIELD_LAST:]
    prs = sum(1 for e in last if e["cls"] == "pr")
    if len(last) >= YIELD_LAST and prs < YIELD_MIN_PR:
        red.append({"item": "global:yield", "stage": "yield",
                    "why": f"{prs} of the last {YIELD_LAST} finished runs produced a PR"})
    hour = [e for e in recent if e["at"] > now - timedelta(hours=FAULT_WINDOW_H)
            and e["cls"] not in ("pr",) + NOT_YIELD]
    tickets = {}
    for e in hour:
        tickets.setdefault(e["cls"], set()).add(e["ticket"])
    for cls, hit in sorted(tickets.items()):
        if len(hit) >= FAULT_TICKETS:
            red.append({"item": f"fault:{cls}", "stage": f"fault:{cls}",
                        "why": f"{cls} on {len(hit)} tickets in {FAULT_WINDOW_H:g}h"})
    return red


def evaluate(events: list, wmerges: list, now: datetime, deliberate: frozenset,
             kill_switch_notes: dict | None = None, ends: list | None = None) -> dict:
    """The whole decision, from data already read. Pure: the replay and the live run share it."""
    lo = now - timedelta(hours=WINDOW_H)
    upto = [(t, x) for t, x in events if t <= now]
    window = [(t, x) for t, x in upto if t > lo]
    merged = [m for m in wmerges if lo < m["at"] <= now]

    counts = {name: 0 for name, _, _ in STAGES}
    dispatched = nothing_ready = 0
    latest_soft = None       # (when, stage): a non-hard, non-deliberate stop
    latest_quiet = None      # when: a deliberate pause
    latest_nothing = None    # when: an idle queue
    for t, text in window:
        if DISPATCHED.match(text):
            dispatched += 1
        elif NOTHING_READY.match(text):
            nothing_ready += 1
            latest_nothing = t
        for name, is_hard, rx in STAGES:
            if rx.match(text):
                counts[name] += 1
                if not is_hard:
                    if name in QUIET_STAGES:
                        latest_quiet = t
                    else:
                        latest_soft = (t, name)
    hard = [n for n, h, _ in STAGES if h and counts[n]]

    red = []
    if not merged:
        if not window:
            stage = "dispatcher-silent"
        elif hard:
            stage = max(hard, key=lambda n: counts[n])
        elif dispatched:
            stage = "after-dispatch"
        else:
            # The newest non-hard signal says whether the queue is idle now.
            # A capacity stop after "nothing ready" is work blocked now; one
            # before it has drained into an idle queue (PR #1515 review major 2).
            latest = max(
                (entry for entry in (
                    (latest_soft[0], latest_soft[1]) if latest_soft else None,
                    (latest_quiet, None) if latest_quiet else None,
                    (latest_nothing, None) if latest_nothing else None,
                ) if entry is not None),
                key=lambda entry: entry[0],
                default=None,
            )
            if latest is None:
                stage = "after-dispatch"
            elif latest[1]:
                stage = latest[1]
            else:
                stage = None  # a deliberate pause or nothing ready
        if stage:
            red.append({"item": f"global:{stage}", "stage": stage,
                        "why": f"0 worker merges in {WINDOW_H:g}h"})

    # Per repo: the current refusal run and the last entry.
    repos = {}
    for t, text in upto:
        m = ENTERING.match(text)
        if m:
            r = repos.setdefault(m.group(1), {})
            r["last_entered"] = t
            r.pop("refused_since", None); r.pop("check", None); r.pop("last_refused", None)
            continue
        m = REFUSED.match(text)
        h = None if m else HOME_PAUSED.match(text)
        p = None if m or h else PACER_PAUSED.match(text)
        if m or h or p:
            found = m or h or p
            name, check = (m.group(1), m.group(3)) if m else (found.group(1), "kill-switch")
            r = repos.setdefault(name, {})
            last = r.get("last_refused")
            if last is None or t - last > timedelta(hours=REFUSAL_GAP_H) or r.get("check") != check:
                r["refused_since"] = t
                r["check"] = check
            r["last_refused"] = t
    pauses = []
    for name, r in sorted(repos.items()):
        r["merges"] = sum(1 for m in merged if m.get("repo") == name)
        since, last = r.get("refused_since"), r.get("last_refused")
        if since is None or now - last > timedelta(hours=CURRENT_H):
            continue  # not refused now
        age_h = (now - since).total_seconds() / 3600
        if r["check"] in deliberate:
            pauses.append({"repo": name, "check": r["check"], "age_h": round(age_h, 1),
                           "note": (kill_switch_notes or {}).get(name, "")})
        elif age_h >= REFUSED_H:
            red.append({"item": f"repo:{name}:{r['check']}", "stage": f"preflight:{r['check']}",
                        "why": f"{name} refused on {r['check']} for {age_h:.0f}h"})

    red += yield_red(ends or [], now)

    return {
        "at": iso(now),
        "status": "RED" if red else "GREEN",
        "window_h": WINDOW_H,
        "worker_merges": len(merged),
        "dispatched": dispatched,
        "nothing_ready": nothing_ready,
        "runs_finished_6h": sum(1 for e in (ends or [])
                                if now - timedelta(hours=YIELD_WINDOW_H) < e["at"] <= now),
        "stage_lines": {k: v for k, v in counts.items() if v},
        "red": red,
        "pauses": pauses,
        "repos": {n: {"merges": r["merges"],
                      "last_entered": iso(r["last_entered"]) if r.get("last_entered") else None,
                      "refused_since": iso(r["refused_since"]) if r.get("refused_since") and now - r["last_refused"] <= timedelta(hours=CURRENT_H) else None,
                      "check": r.get("check") if r.get("refused_since") and now - r["last_refused"] <= timedelta(hours=CURRENT_H) else None}
                  for n, r in sorted(repos.items())},
    }


def new_red(prev_items: list, report: dict) -> list:
    """RED items this run has that the previous run did not: the state change."""
    seen = set(prev_items)
    return [r for r in report["red"] if r["item"] not in seen]


def repair_for(stage: str) -> str:
    if stage in REPAIR:
        return REPAIR[stage]
    if stage.startswith("fault:"):
        return "the run's STOP line in linear-worker.log names the next step"
    return "no named repair: Sana program lead decides"


def escalation_line(items: list) -> str:
    """The Linear-bound text. It names STAGES, never a repo: dispatch.log names client
    repos (PR #1319 r1 blocker), and the names sit in latest.json on this machine.
    No hour count either: alert-to-linear's fingerprint drops digits, so the stage
    list is what makes two states two tickets."""
    by_stage = {}
    for r in items:
        by_stage.setdefault(r["stage"], []).append(r)
    parts = []
    for stage, rows in sorted(by_stage.items()):
        where = f" in {len(rows)} repo(s)" if stage.startswith("preflight:") else ""
        parts.append(f"{stage}{where} ({repair_for(stage)})")
    return ("CRITICAL queue-throughput-watch (ASK-7755): the queue stopped shipping. "
            "New RED: " + "; ".join(parts) + ". Repos and numbers: ~/.local/state/kipi/queue-throughput/latest.json")


def should_file(fresh: list, apply: bool, incomplete: list) -> bool:
    """File only a live, complete run's new RED. A failed gh read can hide the only
    merges in the window, so an incomplete run never files (PR #1319 r1 major 3)."""
    return bool(fresh) and apply and not incomplete


def advance_state(fresh: list, apply: bool, incomplete: list, filed) -> bool:
    """Whether this run's RED items become the "already escalated" memory. Only a live,
    complete run moves it, and only once its filing landed (or nothing needed one):
    a dry run that wrote it made the next --apply run file nothing (PR #1319 r1
    major 2), and a failed filing that wrote it would never be retried."""
    if not apply or incomplete:
        return False
    return not fresh or filed == 0


# ---------------------------------------------------------------- live reads

def gh_merges(slug: str, since: datetime) -> list:
    proc = subprocess.run(
        ["gh", "pr", "list", "-R", slug, "--state", "merged", "--limit", "300",
         "--search", f"merged:>={since.strftime('%Y-%m-%d')}",
         "--json", "number,headRefName,mergedAt"],
        capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"gh pr list {slug}: rc {proc.returncode}")
    return [{"number": p["number"], "branch": p["headRefName"], "mergedAt": p["mergedAt"]}
            for p in json.loads(proc.stdout or "[]")]


def slug_of(path: str) -> str | None:
    proc = subprocess.run(["git", "-C", path, "remote", "get-url", "origin"],
                          capture_output=True, text=True, timeout=30)
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$", proc.stdout.strip())
    return m.group(1) if proc.returncode == 0 and m else None


def kill_switch_note(path: str) -> str:
    try:
        with open(os.path.join(path, ".kipi-no-dispatch"), encoding="utf-8", errors="replace") as fh:
            return fh.readline().strip()[:120]
    except OSError:
        return ""


def state_dir() -> pathlib.Path:
    return pathlib.Path(os.environ.get("KIPI_THROUGHPUT_STATE_DIR")
                        or os.path.expanduser("~/.local/state/kipi/queue-throughput"))


def atomic_write(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.replace(tmp, path)


def worker_log() -> str:
    return os.environ.get("KIPI_WORKER_LOG") or os.path.expanduser("~/.config/kipi/linear-worker.log")


def record_depth(report: dict, path: str | None = None) -> dict:
    """This watcher's verdict into the queue-depth file, through its one writer.

    A RED goes to the file the intake and dispatcher lanes read, not only into a
    ticket in the queue this watches (the circling RCA's Part 0 asked for a watch file)."""
    spec = importlib.util.spec_from_file_location("kipi_triage_health", HERE / "linear-triage-health.py")
    health = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(health)
    reason = "; ".join(f"queue-throughput-watch {r['item']}: {r['why']}" for r in report.get("red") or [])
    return health.update_depth(path or health.depth_file_path(), {
        "throughput_watch": report["status"], "throughput_reason": reason,
        "throughput_at": report["at"]})


def publish_depth(report: dict, incomplete: list, path: str | None = None) -> None:
    """record_depth, and a write that did not land makes the run INCOMPLETE (exit 9):
    the readers treat a stale file as "not over the line", so a silent miss is a
    false GREEN (PR #1359 r1 major)."""
    try:
        record_depth(report, path)
    except OSError as e:
        incomplete.append(f"depth file not written: {e}")


def refresh_problem_classes() -> None:
    """Recount the problem classes (ASK-7785). Here because this job already reads the same
    worker log and merged PRs every 2h from a pinned checkout; a new label would be a second
    clock on one source. Its result never changes this watch's own exit code."""
    if os.environ.get("KIPI_THROUGHPUT_STATE_DIR"):
        return  # a fixture run: never read live GitHub or write live state from it
    script = pathlib.Path(__file__).resolve().parent / "problem_classes.py"
    try:
        out = subprocess.run([sys.executable, str(script), "refresh"], capture_output=True, text=True, timeout=600)
        print((out.stdout + out.stderr).rstrip())
    except (OSError, subprocess.SubprocessError) as e:
        print(f"problem-classes: refresh did not run: {e}")


def cmd_run(args) -> int:
    # Under pytest both the state dir and the worker log must be fixtures.
    live_state = not os.environ.get("KIPI_THROUGHPUT_STATE_DIR") or not os.environ.get("KIPI_WORKER_LOG")
    if os.environ.get("PYTEST_CURRENT_TEST") and (args.apply or live_state):
        print("queue-throughput-watch: refused under pytest on the live path", file=sys.stderr)
        return EXIT_USAGE
    now = datetime.now(timezone.utc)
    log = os.environ.get("KIPI_DISPATCH_LOG") or os.path.expanduser("~/.config/kipi/dispatch.log")
    incomplete = []
    try:
        events = read_events(log, now - timedelta(days=LOOKBACK_D))
    except OSError as e:
        print(f"queue-throughput-watch: cannot read {log}: {e}", file=sys.stderr)
        return EXIT_INCOMPLETE
    try:
        ends = read_run_ends(worker_log(), now - timedelta(hours=YIELD_WINDOW_H))
    except OSError as e:
        ends = []
        incomplete.append(f"worker log unreadable: {e}")
    paths = repo_paths(events)
    hname, hpath = home_repo()
    paths.setdefault(hname, hpath)
    merges = []
    if args.merges:
        merges = json.loads(pathlib.Path(args.merges).read_text())
    else:
        seen_slug = {}
        for name, path in sorted(paths.items()):
            slug = slug_of(path)
            if not slug:
                incomplete.append(f"{name}: no github remote")
                continue
            if slug in seen_slug:
                continue
            seen_slug[slug] = name
            try:
                merges += [dict(m, repo=name) for m in gh_merges(slug, now - timedelta(days=2))]
            except (RuntimeError, subprocess.TimeoutExpired, ValueError) as e:
                incomplete.append(str(e))
    notes = {n: kill_switch_note(p) for n, p in paths.items()}
    report = evaluate(events, worker_merges(merges, events), now, deliberate_checks(), notes, ends)
    report["incomplete"] = incomplete

    sd = state_dir()
    try:
        prev = json.loads((sd / "state.json").read_text()).get("red_items", [])
    except (OSError, ValueError):
        prev = []
    fresh = new_red(prev, report)
    report["new_red"] = [r["item"] for r in fresh]
    report["filed"] = None
    if should_file(fresh, args.apply, incomplete):
        env = dict(os.environ, KIPI_NOTIFY_LABEL="queue-throughput")
        rc = subprocess.run(["bash", str(HERE / "slack-notify.sh"), escalation_line(fresh)], env=env).returncode
        report["filed"] = rc
    if advance_state(fresh, args.apply, incomplete, report["filed"]):
        atomic_write(sd / "state.json", json.dumps({"red_items": [r["item"] for r in report["red"]],
                                                    "at": report["at"]}) + "\n")
    row = json.dumps(report, sort_keys=True)
    sd.mkdir(parents=True, exist_ok=True)
    with open(sd / "receipts.jsonl", "a", encoding="utf-8") as fh:
        fh.write(row + "\n")
    atomic_write(sd / "latest.json", json.dumps(report, indent=1, sort_keys=True) + "\n")
    if args.apply and not incomplete:
        publish_depth(report, incomplete)

    print(f"{report['at']} {report['status']} worker_merges={report['worker_merges']} in {WINDOW_H:g}h "
          f"dispatched={report['dispatched']} nothing_ready={report['nothing_ready']} "
          f"runs_finished={report['runs_finished_6h']}")
    for r in report["red"]:
        print(f"  RED {r['item']}: {r['why']} -> {REPAIR.get(r['stage'], 'no named repair')}")
    for p in report["pauses"]:
        print(f"  PAUSE {p['repo']} {p['check']} {p['age_h']}h {p['note']}")
    for n, r in report["repos"].items():
        print(f"  repo {n}: merges={r['merges']} last_entered={r['last_entered']} refused_since={r['refused_since']} {r['check'] or ''}")
    if fresh:
        why = ("filed rc " + str(report["filed"])) if report["filed"] is not None else \
            ("not filed: incomplete read" if incomplete else "not filed (no --apply)")
        print(f"  new RED -> {why}")
    if args.apply:
        refresh_problem_classes()
    if incomplete:
        print("  INCOMPLETE: " + "; ".join(incomplete))
        return EXIT_INCOMPLETE
    return EXIT_RED if report["red"] else EXIT_GREEN


def cmd_replay(args) -> int:
    """Step through a past span on the real log and print each state change."""
    log = os.environ.get("KIPI_DISPATCH_LOG") or os.path.expanduser("~/.config/kipi/dispatch.log")
    start, end = parse_ts(args.frm), parse_ts(args.to)
    events = read_events(log, start - timedelta(days=LOOKBACK_D))
    merges = json.loads(pathlib.Path(args.merges).read_text())
    wm = worker_merges(merges, events)
    deliberate = deliberate_checks()
    try:
        ends = read_run_ends(worker_log(), start - timedelta(hours=YIELD_WINDOW_H))
    except OSError as e:
        print(f"replay: worker log unreadable ({e}); the yield rules see no runs", file=sys.stderr)
        ends = []
    t, prev, reds = start, None, 0
    while t <= end:
        rep = evaluate(events, wm, t, deliberate, ends=ends)
        items = tuple(sorted(r["item"] for r in rep["red"]))
        if items != prev:
            print(f"{rep['at']} {rep['status']:5} merges={rep['worker_merges']} {' '.join(items)}")
            prev = items
        reds += bool(items)
        t += timedelta(hours=args.step_h)
    print(f"replay: {reds} RED step(s) of {int((end - start).total_seconds() // (args.step_h * 3600)) + 1}")
    return EXIT_GREEN


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd")
    run = sub.add_parser("run")
    run.add_argument("--apply", action="store_true", help="file the escalation through slack-notify.sh")
    run.add_argument("--merges", help="merged-PR JSON instead of gh (a fixture)")
    rp = sub.add_parser("replay")
    rp.add_argument("--merges", required=True)
    rp.add_argument("--from", dest="frm", required=True)
    rp.add_argument("--to", required=True)
    rp.add_argument("--step-h", type=float, default=2.0)
    args = ap.parse_args(argv)
    if args.cmd == "run":
        if args.apply and args.merges:
            print("queue-throughput-watch: --apply refused with a fixture", file=sys.stderr)
            return EXIT_USAGE
        return cmd_run(args)
    if args.cmd == "replay":
        return cmd_replay(args)
    ap.print_help()
    return EXIT_USAGE


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(EXIT_INCOMPLETE)
