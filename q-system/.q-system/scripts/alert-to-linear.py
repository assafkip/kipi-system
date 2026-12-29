#!/usr/bin/env python3
"""File a fleet alert as a Linear issue for Sana. The founder is never paged.

FOUNDER-DIRECTED 2026-08-10, verbatim: "I dont want to see any of these. Any of
the ones that need attention should go to Sana - not me." and then, on being
offered one carve-out for the fable-escalation cap: "the fable escalation should
be gone. I gave it clear instructions."

So there is no founder path here, and no flag that re-opens one. Every alert in
the fleet becomes a Linear ticket on team ASK labelled `owner:sana`, which is the
queue `kipi-dispatch.sh` already drains into agent sessions. That loop exists and
runs; this is a new producer for it, not a new consumer to build.

THE SCAR THIS REPLACES. #general on 2026-08-10 carried 100 messages between 09:35
and 14:06 PDT. 51 were auto-commit naming a file set that changed every turn; 35
were one cole-gtm carve-out notice re-announcing a CONFIG STATE once per run, in
duplicate pairs. The 6 that mattered -- four security reverts of unsanctioned
.claude/ changes, a Notion job dead since 13:00 -- were unreadable underneath.
A channel that reports an unchanged condition on every turn stops being read, and
then the one real alert arrives somewhere nobody looks.

DEDUP IS THE WHOLE POINT. Moving a flood from Slack to Linear would be the same
defect with a new surface, except worse: a Slack message scrolls away and a Linear
ticket has to be closed by hand. So a repeating alert is ONE issue with a comment
counter, keyed on a fingerprint that deliberately ignores the volatile parts (how
many files, which files, what time). "auto-commit left 3 file(s) ... a.py, b.py"
and "auto-commit left 9 file(s) ... c.py" are the same alert and get one ticket.

EXIT CONTRACT, mirroring slack-notify.sh so existing callers are unchanged:
  0  filed (created a ticket, or recorded a repeat on the open one)
  1  attempted and FAILED (reason on stderr, message text preserved there).
     A failed create is also queued in linear-queue.py's offline queue, and the
     next run that files successfully retries it (see _queue_for_retry).
  3  no Linear API key configured -- a setup state, not an error
  4  refused: running under pytest (see the fixture guard)

Never raises. This is called from Stop hooks and launchd jobs; an alerting path
that can crash its caller is worse than the alert being lost.
"""
from __future__ import annotations

import bisect
import contextlib
import datetime
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_NO_KEY = 3
EXIT_REFUSED_FIXTURE = 4

TEAM_KEY = os.environ.get("KIPI_LINEAR_TEAM", "ASK")
OWNER_LABEL = "owner:sana"

# THE MARK THAT SAYS "A MACHINE FILED THIS, NOBODY ROUTED IT" (ASK-882).
#
# Measured on the live board 2026-08-16: 873 issues, 229 of them carrying no
# project at all -- created, never routed. Automated inflow outran manual triage,
# and the reason it could is that an auto-filed ticket lands in Backlog looking
# exactly like work a human scoped and put there. There is no field to filter on,
# so "everything a scanner filed today" is not a query anyone can write.
#
# WHY A LABEL AND NOT LINEAR'S OWN TRIAGE FEATURE. Team Triage is real and it IS
# reachable from the API -- `TeamUpdateInput.triageEnabled` exists, and ASK reads
# `triageEnabled: false` (introspected 2026-08-16, so this is measured, not
# assumed). It was still the wrong instrument here, for two reasons:
#
#   1. A triage-type state is NOT a backlog-type state, and both drains filter on
#      the type: linear-worker.sh:546 refuses anything whose state type is not in
#      ("backlog", "unstarted"), and linear-dor-drafter.py:194 draws its
#      DRAFTABLE_STATE_TYPES from the same pair. Flipping the flag would route
#      every new automated ticket into a state neither consumer can see, which
#      stops the flood by stopping the drain. That is not a gate, it is an outage.
#   2. Linear Triage terminates in a human pressing accept or decline. The board
#      problem was never that nobody could SEE the inflow; it was that outflow is
#      manual while inflow is not. A queue whose exit is a person is the same
#      bottleneck wearing a feature's name.
#
# So the mark is additive: the ticket still lands in Backlog where the existing
# drain already reaches it, and it carries one extra label that makes "unrouted
# machine output" a filterable set for the first time. Nothing is gated OFF.
TRIAGE_LABEL = "needs-triage"

TRIAGE_LABEL_DESCRIPTION = (
    "Filed by an automated producer, not routed by a human or a process. "
    "The issue is real work until triage says otherwise -- volume from one "
    "detector is a signal about the detector, not N separate problems. "
    "Cleared by giving the issue a project (routing it) or closing it. "
    "Written by any automated filer; measured by linear-triage-health.py."
)

# A repeat inside this window updates the counter silently. Past it, the ticket
# gets a comment so a condition that is STILL true a day later is visible as
# still-true rather than as one stale ticket nobody has touched.
REPEAT_COMMENT_AFTER_HOURS = 12
# THE ONE ANSWER TO "IS THIS TICKET CLOSED?" in this file (ASK-7845). "duplicate"
# is a closed state type on this team. Two sites each listed only completed and
# canceled, so a refire was counted onto a closed duplicate, and an over-budget
# alert was commented onto a closed digest; review found the second site after
# the first was fixed by hand. Every open check reads ticket_is_open().
CLOSED_STATE_TYPES = ("completed", "canceled", "duplicate")


def ticket_is_open(issue: dict) -> bool:
    """True when Linear returned the issue and its state type is not a closed one."""
    st = ((issue.get("state") or {}).get("type") or "").lower()
    return bool(issue.get("id")) and st not in CLOSED_STATE_TYPES

# THE SUSTAINED-FAILURE RULE, SCOPED TO EXACTLY ONE SHAPE (ASK-2013).
#
# ONE hardcoded fingerprint, not a config file and not an allowlist, because the
# global version of this rule was MEASURED and it destroys real work:
# `q-system/.q-system/tests/replay_alert_sustained_rule.py --rule global`
# replays 702 real alert tickets from a 45-day window and loses 8 of the 11 that
# Sana actually worked (ASK-2058, 1698, 1694, 1224, 1212, 1146, 1144, 1136).
# Recurrence does not separate the work from the noise on this board; it very
# nearly inverts it. So the rule applies where the evidence supports it and
# nowhere else.
#
# This hash is the shape "[kipi-system] converge ASK-N: stalled at 'REQUEST
# CHANGES', no code change in round N" -- the highest-volume fingerprint in that
# window (5 tickets) with ZERO of them worked. It is a literal rather than
# `fingerprint(<example>)` on purpose: a change to _VOLATILE should turn
# test_sustained_fingerprint_is_the_converge_stall_shape RED, not silently
# re-point the rule at whatever shape the new normalizer produces.
#
# The `[kipi-system]` prefix is part of the normalized text, so another instance
# firing the same condition hashes differently and is untouched by this. That is
# what keeps a fleet-synced file safe to change here.
SUSTAINED_FINGERPRINT = "b9e91e84bf2bdfd6"

# Observations of the shape (counted on the CREATE path only) before a ticket is
# opened. 2 = "not on a single failure".
SUSTAINED_MIN_OBSERVATIONS = 2


def sustained_defers(fp: str, observations: int) -> bool:
    """True when this observation must NOT open a ticket yet.

    `observations` INCLUDES the one being decided, and counts only firings that
    reached the create path -- a repeat landing on an already-open ticket never
    gets here, so this is "how many separate tickets this shape would have
    opened", not "how many times it fired".

    The single decision point for the rule, so the replay can score the same
    predicate production runs instead of restating it: a test that retypes the
    rule agrees on the day it is written and stops describing the system the
    moment the rule moves.
    """
    return fp == SUSTAINED_FINGERPRINT and observations < SUSTAINED_MIN_OBSERVATIONS


# THE INTAKE BUDGET (ASK-3948): a flood breaker on NEW tickets, nothing more.
#
# Why these numbers and not the plan's "10 a day plus a second-firing rule"
# (NEW-4 of stuck-work-synthesis-2026-11-07.md): both were measured against the
# work Sana actually did, and both lose it.
#   * Second firing first: `replay_alert_sustained_rule.py --rule global` loses
#     8 of 11 worked tickets (ASK-2013, D9). Not built.
#   * The cap, scored by `replay_alert_sustained_rule.py --rule flood --cap N`
#     on the 30-day window captured 2026-11-28 (1,342 tickets, LOCAL days, the
#     production predicate), with 2 per detector: cap 10 digests 7 worked
#     tickets, 15 digests 5, 20 digests 1, 25 digests 0. So 25. A first cut at
#     15 came from a sketch on UTC days; the late-evening follow-main tickets
#     of 10-31 are what moved it.
#   * Spillover rides this path but is NOT alert intake: 975 of 1,341 tickets
#     in that 30-day window, 165 of them worked. Capping it loses about 150
#     worked tickets. Its own limit is NEW-5 (ASK-3949), so it is outside the
#     budget entirely and does not use it up.
# The exempt classes still use a slot, and are never refused by it. A per-job
# launchd watchdog run is the exception: it is ONE incident, so its alerts share
# one global slot per day instead of one per job.
BUDGET_GLOBAL_PER_DAY = 25
BUDGET_PER_DETECTOR_PER_DAY = 2

# A per-job launchd watchdog alert is the unit of work (ASK-7895): the watchdog
# used to aggregate every failing job into one fingerprint, and the per-detector
# cap would digest every job after the second, which is the same silent drop one
# layer later. These are deduped by exact job label, so a repeat costs nothing;
# only a NEW failing job opens a ticket.
_PER_JOB_WATCHDOG_ALERT = re.compile(
    r"launchd watchdog: [^\s]+ \(", re.IGNORECASE)
# Its own class because the GLOBAL charge is per incident, not per ticket: 21
# jobs failing together must not spend 21 of the 25 slots and digest the rest of
# the day's alerts from other detectors (ASK-7895 codex review, minor).
WATCHDOG_JOB_BUDGET_CLASS = "exempt-watchdog"
BUDGET_EXEMPT_CLASSES = ("exempt", WATCHDOG_JOB_BUDGET_CLASS)

# Security, data loss, a red main, the queue's own alarms. Code, not config: a class
# that pages through any budget is a decision, and a decision is reviewed. The
# security branch is the same words is_noise's override trusts.
_BUDGET_EXEMPT = re.compile(
    r"unsanctioned|reverted|SECURITY"
    # The drain's own escalation names an alert about to be lost.
    r"|data loss|lost data|a queued alert failed \d+ retries"
    r"|red on (?:origin/)?main|main is red"
    # THE QUEUE'S OWN ALARMS (ASK-7789, 2026-12-21). Over the queue line every
    # budgeted alert digests, and these two were budgeted, so the two signals
    # that say the queue is out of hand vanished into the digest exactly when it
    # was. Matched on each producer's own words: linear-triage-health.py
    # breaches() and queue-throughput-watch.py escalation_line().
    r"|open non-held over the line of \d+"
    r"|queue-throughput-watch \(ASK-7755\): the queue stopped shipping"
    # No disk entry: free-disk levels never file (RULE-2026-12-21-NODISKTICKET),
    # and no_consumer() refuses them before this list is read.
    # RULE-2026-12-16-LOUDCAP: a model-gate cap that refuses calls stops a job's work for the
    # day. 2026-12-17 its one alert was digested and an agent found the cap hours later.
    # model_gate.check sends it once per job per day, so this cannot flood.
    r"|model gate \(enforce\):[^\n]*calls refused"
    # The unusable-ledger line refuses every job's calls (PR #1266 review, minor 1).
    r"|model gate:[^\n]*mode enforce, refusing calls",
    re.IGNORECASE)
# spillover-linear-check.py's shape: "spillover <id> (<severity>) from <src>:".
# The id is `sp-...` OR `defer-...`; matching only `sp-` budgeted 5 worked
# tickets in the 30-day replay (ASK-4207..4210, 4504).
_SPILLOVER = re.compile(r"^\s*spillover\s+\S+\s+\([a-z]+\)\s+from\s", re.IGNORECASE)
_INSTANCE_PREFIX = re.compile(r"^\s*(?:\[[^\]]*\]\s*)+")


def alert_detector(message: str) -> str:
    """Which job raised this alert, for the per-detector cap.

    The text before the first colon, with the `[instance]` prefix dropped: the
    prefix names a checkout, and one detector firing from five worktrees
    (`[kipi-system-ask-4948] disk-janitor: ...`) is one detector, not five.
    Digits go, so "PR #90" and "PR #91" are the same job.
    """
    body = _INSTANCE_PREFIX.sub("", message or "").strip().lower()
    head = body.split(":", 1)[0] if ":" in body[:60] else " ".join(body.split()[:3])
    # Stop at the first path: "follow-main conflict in /Users/...: x" would
    # otherwise key the detector on a machine path.
    head = re.split(r"\s\S*/", " " + head, maxsplit=1)[0]
    head = re.sub(r"[^a-z -]+", " ", head)
    return " ".join(head.split())[:40] or "unknown"


def budget_class(message: str) -> str:
    """'spillover' (outside the budget), 'exempt' (counted, never refused),
    'exempt-watchdog' (one shared global slot per day), or 'budgeted'. One
    function so the replay scores what production decides."""
    if _SPILLOVER.search(message or ""):
        return "spillover"
    if _PER_JOB_WATCHDOG_ALERT.search(message or ""):
        return WATCHDOG_JOB_BUDGET_CLASS
    if _BUDGET_EXEMPT.search(message or ""):
        return "exempt"
    return "budgeted"


# THE QUEUE-DEPTH TERM (ASK-7789 intake lane, 2026-12-21).
#
# why: every limit above is a per-day counter. 25 a day here plus 25 a day in
# chief is a standing allowance of up to 50 new alert tickets a day against 37
# Done a day from all sources, so the budget capped a flood and still
# guaranteed growth: 126 open on 12-13 to 574 on 12-21 with every budget in
# force. Over the line, a budgeted alert goes to the digest it already uses
# when the day's budget is spent. Exempt (security, main red, data loss, the
# queue's own depth and yield alarms) and spillover still file (a disk level is
# refused before this, RULE-2026-12-21-NODISKTICKET): the founder, 2026-12-15, "it shouldn't keep the
# instances from opening tickets for actual work".
#
# The number is not ours. linear-triage-health.py's update_depth() is the one
# writer of the file (ASK-7755) and owns the line (QUEUE_DEPTH_LINE there);
# this reads its `over_line` so the two can never disagree about where it is.
QUEUE_DEPTH_FILE = os.path.expanduser("~/.config/kipi/queue-depth.json")
# A depth read older than this is ignored and the alert is judged on the day's
# budget alone. Fail toward filing: a writer that died must not mute the fleet.
QUEUE_DEPTH_MAX_AGE_HOURS = 6


def queue_depth_path() -> str:
    """The override, else the live file, but the live file ONLY when this run's
    state dir is the production one. Every test redirects _state_dir (the
    isolated_state fixtures), so a test reads `<tmp>/queue-depth.json` and can
    never pick up the live board's depth; the retry-queue guard draws the same
    line with the same two functions."""
    override = os.environ.get("KIPI_QUEUE_DEPTH_FILE", "").strip()
    if override:
        return override
    if _state_dir() == _default_state_dir():
        return QUEUE_DEPTH_FILE
    return os.path.join(_state_dir(), "queue-depth.json")


def read_queue_depth(now: float, path: str | None = None) -> tuple[dict | None, str | None]:
    """(depth, note). depth is {"over_line", "open_non_held", "line"} from a fresh
    file, else None with a one-line note saying why it was ignored."""
    path = path or queue_depth_path()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        ts = datetime.datetime.fromisoformat(str(data["ts"]).replace("Z", "+00:00"))
        age = now - ts.timestamp()
    except FileNotFoundError:
        return None, f"queue depth: {path} missing; judged on the day's budget only"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return None, (f"queue depth: {path} unreadable ({type(exc).__name__}); "
                      "judged on the day's budget only")
    # A stamp from the future is as unusable as an old one (a fixture clock, a
    # skewed writer); five minutes covers honest skew.
    if age > QUEUE_DEPTH_MAX_AGE_HOURS * 3600 or age < -300:
        return None, (f"queue depth: {path} is {age / 3600:.1f}h old (limit "
                      f"{QUEUE_DEPTH_MAX_AGE_HOURS}h); judged on the day's budget only")
    return {"over_line": data.get("over_line") is True,
            "open_non_held": data.get("open_non_held"),
            "line": data.get("line")}, None


# A REPEAT ON A LATER DAY IS NOT A FLOOD (ASK-7789 intake lane, 2026-12-22).
#
# why: over the queue line every NEW shape digests, and _digest gives the shape
# no issue_id, so a job that fails again the next day is a new shape again and
# digests again. The daily consulting sync failed 12-18, 19, 20 and 21 and no
# builder saw it. Measured on the digest tickets' own comments (ASK-6810, 6817,
# 7066, 7162: every digest since the first, 2026-12-10 to 12-22, 305 entries):
# 234 shapes, 56 digested on 2+ distinct days, and 51 of the 56 never had a
# ticket of their own. 47 of the 56 name a ticket as their subject
# (critical-stall's "critical ticket ASK-n", converge ASK-n, dispatch skip
# ASK-n): that ticket is already in the queue, so a second ticket would be the
# flood. The other 9 are the persistent ones, at most 6 on any day.
#
# So a repeat leaves the digest when: budgeted, digested on an earlier day in
# the last REPEAT_WINDOW_DAYS, and naming no ticket as its subject. It skips
# only the queue-line term; the day budget (25 fleet-wide, 2 per detector)
# still applies, so a detector repeating across many worktrees stays bounded.
# A machine condition never gets here: no_consumer() refuses it first
# (RULE-2026-12-21-NOUNBUILDABLE).
REPEAT_WINDOW_DAYS = 7
# "(ASK-3816)" right after a detector's name is its provenance, not a subject.
_PROVENANCE_ID = re.compile(r"\(\s*[A-Z][A-Z0-9]*-\d+\s*\)")
_TICKET_ID = re.compile(r"\b[A-Z][A-Z0-9]*-\d+\b")


def names_ticket_subject(message: str) -> bool:
    """True when the line is about a ticket that already exists."""
    return bool(_TICKET_ID.search(_PROVENANCE_ID.sub(" ", message or "")))


def persistent_repeat(prior: dict, message: str, now: float) -> str:
    """'' or why this budgeted alert is a persistent repeat (see above)."""
    earlier = str((prior or {}).get("digested_day") or "")
    if not earlier or names_ticket_subject(message):
        return ""
    try:
        gap = (datetime.date.fromisoformat(_budget_day(now))
               - datetime.date.fromisoformat(earlier)).days
    except ValueError:
        return ""
    if 1 <= gap <= REPEAT_WINDOW_DAYS:
        return f"persistent repeat: digested {earlier}, again {gap} day(s) later"
    return ""


def budget_admits(tally: dict, detector: str, klass: str,
                  depth: dict | None = None) -> tuple[bool, str]:
    """(admit, reason). `tally` is today's {"global": n, "detectors": {d: n}}
    BEFORE this alert; `depth` is read_queue_depth's dict or None. Pure, so the
    replay and the tests call this exact rule."""
    if klass == "spillover" or klass in BUDGET_EXEMPT_CLASSES:
        return True, klass
    if depth and depth.get("over_line"):
        return False, (f"queue over the line: {depth.get('open_non_held', '?')} open "
                       f"non-held, line {depth.get('line', '?')}")
    used = int(tally.get("global", 0))
    if used >= BUDGET_GLOBAL_PER_DAY:
        return False, f"global budget {BUDGET_GLOBAL_PER_DAY} a day used"
    mine = int((tally.get("detectors") or {}).get(detector, 0))
    if mine >= BUDGET_PER_DETECTOR_PER_DAY:
        return False, (f"detector '{detector}' used its "
                       f"{BUDGET_PER_DETECTOR_PER_DAY} a day")
    return True, "within budget"


def budget_charge(tally: dict, detector: str, klass: str, sign: int = 1) -> dict:
    """The tally after charging (sign=1) or refunding (sign=-1) one ticket.

    A watchdog run's per-job alerts share ONE global slot per day. The first
    new job charges it and the rest ride it; a refund gives it back only when
    the last charged job is refunded, so one failed create cannot free a slot
    another job is still using. Other exempt classes keep their one-slot-per-
    ticket accounting.
    """
    if klass == "spillover":
        return tally
    groups = dict(tally.get("metered_exempt") or {})
    out = {"global": max(0, int(tally.get("global", 0))),
           "detectors": dict(tally.get("detectors") or {})}
    if groups:
        out["metered_exempt"] = groups
    if klass == WATCHDOG_JOB_BUDGET_CLASS:
        prior = int(groups.get(klass, 0))
        total = max(0, prior + sign)
        if prior == total:
            return tally
        groups[klass] = total
        out["metered_exempt"] = groups
        if prior == 0:
            out["global"] += 1
        elif total == 0:
            out["global"] = max(0, out["global"] - 1)
        return out
    out["global"] = max(0, out["global"] + sign)
    if klass == "budgeted":
        out["detectors"][detector] = max(
            0, int(out["detectors"].get(detector, 0)) + sign)
    return out


def _default_state_dir() -> str:
    """The production state dir. Kept apart from _state_dir so the retry-queue
    guard can tell a redirected (test) state dir from the real one."""
    return os.path.join(
        os.path.expanduser("~"), ".cache", "kipi", "alert-to-linear")


def _state_dir() -> str:
    """Fingerprint -> ticket map, OUTSIDE any repo.

    why (carried from auto-commit.py's ASK-603 fix): state written inside a
    project becomes an uncommitted file, which is a thing the fleet alerts ON,
    which would rewrite the state, which alerts again. The cache would be its
    own alarm.
    """
    return _default_state_dir()


# Volatile spans, stripped before fingerprinting. Order matters: paths before
# bare numbers, or the digits inside a path are gone before the path matches.
#
# THE PATH RULE IS "CONTAINS A SLASH", not "starts with one. First attempt used
# `(?:/[\w.@+-]+){2,}` and the suite caught it immediately: every real
# auto-commit line names RELATIVE paths (`.prd-os/issues/lane-h.md`), so the
# anchored pattern matched nothing, the trailing filename was stripped by the
# extension rule, and the surviving `.prd-os/issues/` residue differed per
# message. Four identical alerts produced four fingerprints -- the exact flood
# this file exists to stop, reproduced inside the fix.
_VOLATILE = [
    # ASK-5453: disk-janitor's exhausted alert ends with a census of the biggest dirs
    # under ~, whose names and sizes move daily; one condition, one ticket.
    (re.compile(r"; largest under ~:.*$"), " "),
    (re.compile(r"\[\d{4}-\d{2}-\d{2}[^\]]*\]"), " "),      # trailing timestamps
    (re.compile(r"\d{4}-\d{2}-\d{2}T[\d:.+Z-]+"), " "),     # iso stamps
    (re.compile(r"\d{4}-\d{2}-\d{2}"), " "),                # bare dates
    (re.compile(r"\S*/\S*"), " "),                          # any path-shaped token
    (re.compile(r"[\w.-]+\.(?:py|json|md|sh|yaml|yml|jsonl|html|txt|lock)\b"), " "),
    (re.compile(r"\(\+\d+ more\)"), " "),
    (re.compile(r"\b[0-9a-f]{7,40}\b"), " "),               # sha / run ids
    (re.compile(r"\d+"), " "),                              # every remaining count
    # PUNCTUATION IS RESIDUE, and it split tickets. Found by a live check, not by
    # the suite: with 2 files the separators survive as ", ", with 1 file they do
    # not, so two firings of ONE condition hashed differently and opened two
    # tickets. The suite missed it because every real #general fixture names
    # paths WITH slashes, and `\S*/\S*` is greedy enough to swallow the trailing
    # comma along with the token -- so the bug is invisible exactly where the
    # fixtures live and appears on any message naming a bare filename.
    # Word content decides the fingerprint; nothing else does.
    (re.compile(r"[^a-z0-9 ]+"), " "),
    (re.compile(r"\s+"), " "),
]


# A KEYED SHAPE: one ticket per key whose content is replaced, not appended
# (ASK-7789). Group 1 of this pattern is the key.
_KEYED_HEAD = r"(nightly red: [\w.-]+ [\w.-]+ full suite)"
_KEYED = re.compile(_KEYED_HEAD, re.IGNORECASE)
# linear-worker.sh is_fleet_alert() skips every body with kipi-alert-fingerprint,
# and linear-alert-triage.py held ASK-7108 four nights before a builder saw it. A
# keyed ticket is built from its own line, so it is filed ready: this marker, a
# Definition of Ready, and no needs-triage label.
KEYED_MARKER = "kipi-alert-keyed"
_ALERT_COMMENT = re.compile(r"<!-- kipi-alert-fingerprint: (\w+) -->")
# Constant text on purpose: the failing ids and commands live in the alert block,
# the one part that is replaced, so this section cannot go stale beside it.
KEYED_DOR = """## Definition of Ready

### Problem
The scheduled full suite of the repo and workflow named in the alert block above is red on main, and a red main refuses commits in that repo. alert-to-linear.py replaces the block when the failing set changes.

### Approach
Class each failing id first: a regression (name the commit), a moved pin, a read of outside state, or order dependence. Fix it at that cause. Never delete, skip, xfail or loosen a test to get green.

### Reproducer
In a clean checkout of that repo's main, run the "Reproduce one" command from the alert block. The gh command beside it lists every failing id.

### Acceptance criteria
- [ ] The id in "Reproduce one" fails on main before the change and passes after it.
- [ ] Every id the gh command lists passes, each fixed at its cause.
- [ ] The next scheduled run of that workflow succeeds; fleet-full-suite-scan.py then closes this ticket."""
_DOR_HEADING = re.compile(r"(?mi)^#{1,6}[ \t]+definition of ready\b")

# THE KEY THAT TAKES OVER AN OLDER TICKET (ASK-7789). Before the key, chief's red
# nightly rode the doors line and its repeats were counted on ASK-7108, which the
# tests agent works. A literal, like SUSTAINED_FINGERPRINT, so a change to the
# normalizer turns test_the_chief_nightly_key_takes_over_its_old_ticket red
# rather than re-pointing this. Read only while the key has no ticket of its own.
_SUCCEEDS = {
    "a595d4c71444fc79": "ASK-7108",
    # The watchdog's no-mover ticket of chief continues the old combined ticket,
    # which lies in the project Chief since 2026-12-29 (ASK-3829-c4p-mover).
    "65e8ed9469eccff7": "ASK-8247",
}


def _successor_of(prior: dict, fp: str) -> dict:
    if prior.get("issue_id") or fp not in _SUCCEEDS:
        return prior
    return {**prior, "issue_id": _SUCCEEDS[fp], "identifier": _SUCCEEDS[fp]}


ISSUE_DESC_QUERY = """
query($id: String!) {
  issue(id: $id) { id description team { id } labels { nodes { id name } } }
}
"""
_FENCE = re.compile(r"```\n.*?\n```", re.DOTALL)


def _keyed_body(desc: str, message: str) -> str:
    """`desc` with its first fenced block swapped for `message`, the alert marker
    turned into KEYED_MARKER and the Definition of Ready added when it has none.
    Everything else (an agent's note, a triage section) is kept. A body whose
    block was edited away gets it back on top."""
    block = f"```\n{message}\n```"
    new = (_FENCE.sub(lambda _m: block, desc, count=1) if _FENCE.search(desc or "")
           else f"{block}\n\n{desc or ''}")
    new = _ALERT_COMMENT.sub(lambda m: f"<!-- {KEYED_MARKER}: {m.group(1)} -->", new)
    if not _DOR_HEADING.search(_FENCE.sub("", new)):
        new = f"{new.rstrip()}\n\n{KEYED_DOR}"
    return new


def _open_state_id(ln, team_id: str) -> str:
    """The team's first `backlog` state, else its first `unstarted`, else ""."""
    nodes = (((ln.graphql(ln.TEAM_STATES_QUERY, {"teamId": team_id}).get("team")
               or {}).get("states") or {}).get("nodes") or [])
    order = {"backlog": 0, "unstarted": 1}
    mine = sorted((n for n in nodes if n.get("type") in order),
                  key=lambda n: (order[n["type"]], n.get("position") or 0))
    return mine[0]["id"] if mine else ""


def _replace_keyed_content(ln, issue_id: str, message: str, reopen: bool = False) -> bool:
    """Put the new failing set on the ticket. True when Linear took it; a failure
    leaves the ticket as it was; the caller answers EXIT_FAILED, so the scan does
    not record the set as told and sends it again next run.

    A ticket that still carries the alert marker was filed before the key: it also
    loses the two triage labels, takes the keyed title and moves to the repo's
    project. Only then, so a later rewrite never undoes a route someone chose.
    `reopen` puts a ticket --recovered closed back in the backlog, same write."""
    try:
        issue = (ln.graphql(ISSUE_DESC_QUERY, {"id": issue_id}) or {}).get("issue") or {}
        if not issue.get("id"):
            return False
        desc = issue.get("description") or ""
        change = {"description": _keyed_body(desc, message)}
        team_id = (issue.get("team") or {}).get("id") or ""
        if reopen:
            change["stateId"] = _open_state_id(ln, team_id)
            if not change["stateId"]:
                return False
        if _ALERT_COMMENT.search(desc):
            change["title"] = title_for(message)
            drop = [n["id"] for n in ((issue.get("labels") or {}).get("nodes") or [])
                    if n.get("name") in (TRIAGE_LABEL, "triage:held")]
            if drop:
                change["removedLabelIds"] = drop
            project = _project_id_for(ln, team_id, project_candidates(message))
            if project:
                change["projectId"] = project
        data = ln.graphql(ln.ISSUE_UPDATE, {"id": issue_id, "input": change})
        return bool(((data or {}).get("issueUpdate") or {}).get("success"))
    except Exception:
        return False


# ROLLUP ALERTS WHOSE TAIL IS A LIST OF JOB NAMES (ASK-6972). Job names are
# words, so _VOLATILE keeps them, and a rollup whose job set changed between runs
# hashed new every run: 50 launchd-watchdog and 15 launchd-fleet tickets in 30
# days, one per firing, each closed as Duplicate by hand. The list is cut here,
# per KNOWN shape, rather than by a generic "drop words after a colon" rule,
# because that rule would also merge two genuinely different alerts from one
# detector. A new rollup emitter gets its own line here and a test with its real
# text. Group 1 is kept; the list between group 1 and group 2 is dropped; group 2
# keeps a suffix that is its own condition ("[NOT filed to Linear: N]" means the
# watchdog's per-job filing failed, which must not count on the plain ticket).
# A per-job launchd watchdog alert (ASK-7895). The label is the job's identity,
# so it is kept EXACT in the fingerprint instead of passing through _VOLATILE,
# which strips digits and punctuation and would merge `job-1` with `job-2` (and
# `daily_books` with `daily-books`). The legacy aggregate shape below is still
# collapsed for old deployed copies and historical replay.
_WATCHDOG_JOB_HEAD = re.compile(
    r"^((?:\[[^\]]*\]\s*)*)launchd watchdog: "
    r"([a-z0-9][a-z0-9._-]*\.[a-z0-9._-]+)(?=\s|$)",
    re.IGNORECASE)
_WATCHDOG_NOT_FILED = re.compile(r"\[not filed to linear:\s*\d+\]", re.IGNORECASE)
_ROLLUP_LISTS = [
    # launchd-health-check.py: "launchd watchdog: N job issue(s) -- a (x), b (y)"
    re.compile(r"(launchd watchdog: \d+ job issue\(s\)) -- .*?((?: \[not filed to linear: \d+\])?)$",
               re.DOTALL),
    # consulting pipeline/launchd_watch.py:
    # "launchd fleet: N job(s) reporting a nonzero last exit: a (exit 1) ...; b ..."
    re.compile(r"(launchd fleet: \d+ job\(s\) reporting a nonzero last exit): .*()$",
               re.DOTALL),
    # linear-triage-health.py (ASK-7111): keep the project and dormant-issue
    # detail in the ticket body, not in the dedupe key. The tail varies run to
    # run; the condition does not, so one condition stays one ticket.
    re.compile(r"(linear-triage-health:.*?drain is owner:sana -> kipi-dispatch\.sh\.).*()$",
               re.DOTALL),
    # Its sibling for a scheduled workflow that runs no suite: same cut, an
    # ordinary budgeted alert that goes to triage.
    re.compile(r"(scheduled red: [\w.-]+ [\w.-]+ workflow).*()$", re.DOTALL),
    # fleet-full-suite-scan.py nightly_head() (ASK-7789): one ticket per repo and
    # workflow. The failing set, run and conclusion are the ticket's content, and
    # the green line ("... full suite green again") has the same key, so
    # --recovered closes the ticket the red line opened.
    re.compile(_KEYED_HEAD + r".*()$", re.DOTALL),
]


def fingerprint(message: str) -> str:
    """Stable id for 'the same alert, said again'.

    Everything that varies between two firings of one condition is removed, so
    the dedup key is the SHAPE of the alert. This is what turns 51 auto-commit
    messages into one ticket. Tested directly: test_alert_to_linear.py pins the
    real 2026-08-10 #general strings as same-fingerprint pairs.
    """
    raw = message.strip()
    job = _WATCHDOG_JOB_HEAD.match(raw)
    if job:
        identity = (f"{job.group(1).lower()}launchd watchdog job "
                    f"{job.group(2)}")
        if _WATCHDOG_NOT_FILED.search(raw):
            identity += " [not filed to linear]"
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    norm = raw.lower()
    for pattern in _ROLLUP_LISTS:
        norm = pattern.sub(r"\1\2", norm)
    for pattern, repl in _VOLATILE:
        norm = pattern.sub(repl, norm)
    return hashlib.sha256(norm.strip().encode("utf-8")).hexdigest()[:16]


def title_for(message: str) -> str:
    """A ticket title a human can scan in a list. One line, bounded."""
    line = " ".join(message.strip().split())
    keyed = _KEYED.search(line)
    if keyed:       # the run and the failing ids change; the title does not
        return f"{line[:keyed.end()]} failed, main is red"
    return line[:110] + ("..." if len(line) > 110 else "")


# Alert shapes that are pure all-clear / no-op confirmations: nothing is broken
# and nothing needs Sana's attention, so filing+closing a ticket for each one is
# pure overhead. Evidence: the Linear cleanup on 2026-08-16 found 50 open
# tickets matching these exact shapes, none carrying content beyond the
# confirmation itself. An EXPLICIT allowlist, not a heuristic -- a message that
# matches nothing here still files a ticket, so widening this list is a
# deliberate decision, not drift.
_NOISE_PATTERNS = [
    # "kipi heartbeat: RESUMED after 99 min down" (ASK-771/807/813) -- the
    # outage already ended by the time this fires; nothing is left to fix.
    re.compile(r"heartbeat:\s*RESUMED after \d+\s*min down", re.IGNORECASE),
    # "armed .claude/ integrity tripwire: 45 file(s) baselined" (ASK-862/790/
    # 703/814) -- establishing a baseline, not a detected change. The
    # unsanctioned/reverted override below is what keeps this from ever
    # matching a real detection like ASK-870.
    re.compile(r"armed .*tripwire.*baselined", re.IGNORECASE),
    # "Reddit paste-list ...: nothing due to paste. Job ran fine" (ASK-720) --
    # explicit no-op, the job's own text says nothing happened.
    re.compile(r"nothing due to paste\.?\s*Job ran fine", re.IGNORECASE),
    # "Daily X tool post scheduled for ... (auto-posted, cancel in Publer if
    # off)" (ASK-704) -- confirms a routine scheduled action already
    # completed successfully.
    re.compile(r"scheduled for .*\(auto-posted", re.IGNORECASE),
    # "converge ASK-700: APPROVE, PR #141 auto-merge armed" (ASK-706) -- a
    # SUCCESS confirmation. Contrast with "converge ... stalled at 'BLOCK'",
    # which must still file (ASK-702).
    re.compile(r"converge .*:\s*APPROVE.*auto-merge armed", re.IGNORECASE),
    # "delivery self-heal tier 3 STARTED on ...: dispatching a fix-agent"
    # (ASK-723) -- the self-heal loop already owns this; a STARTED notice is
    # not a thing for Sana to act on. A tier that FAILED or gave up still
    # files, since this pattern only matches STARTED.
    re.compile(r"delivery self-heal tier \d+ STARTED", re.IGNORECASE),
    # "probe: local endpoints only, ASK-447" (ASK-737/739) -- a routine probe
    # result with no failure described.
    re.compile(r"probe: local endpoints only", re.IGNORECASE),
    # "kipi dispatch: hit the daily cap of 10 issues (~60 agent sessions). Not
    # an error -- the loop is resting until 7am..." (ASK-884) -- a rate limit
    # working as designed. The alert's own text says "Not an error", and the
    # loop resumes by itself at the reset hour, so there is nothing to act on.
    # Filed 21:17 on 2026-08-16, AFTER this list shipped earlier the same day:
    # the shape was simply unseen, not excluded.
    #
    # NARROW ON PURPOSE. kipi-dispatch.sh pages about three other things
    # (:449 could not record a live run, :1335 could not launch, :1379 launched
    # but died immediately) and every one of those is a real problem from the
    # SAME emitter. Anchoring on the literal cap phrase plus the digits means a
    # dispatch FAILURE can never ride in behind the routine cap notice; a
    # bare "dispatch:" prefix match would have swallowed all three.
    re.compile(r"dispatch:\s*hit the daily cap of \d+ issues", re.IGNORECASE),
]


def is_noise(message: str) -> bool:
    """True for a pure all-clear/no-op alert that should never become a ticket.

    THE OVERRIDE COMES FIRST AND WINS. ASK-870 ("SECURITY: unsanctioned
    .claude/ change -- 1 modified ... reverted 1") was wrongly canceled during
    the 2026-08-16 cleanup by a reviewer that treated it as the same shape as
    the routine "armed tripwire: N baselined" tickets. A real detected change
    always carries "unsanctioned" or "reverted" or "SECURITY" in its text; a
    routine baseline-arm never does. Checking that first means a future
    pattern added to _NOISE_PATTERNS can never repeat that mistake by
    accident -- the override applies to every pattern above, not just the
    tripwire one.
    """
    if re.search(r"unsanctioned|reverted|SECURITY", message, re.IGNORECASE):
        return False
    return any(p.search(message) for p in _NOISE_PATTERNS)


def _noise_log_path() -> str:
    return os.path.join(_state_dir(), "noise.log")


def _log_noise(message: str, now: float) -> None:
    """Never drop an alert silently -- log it locally instead of filing a
    ticket. Never raises, same posture as every other write on this path."""
    try:
        os.makedirs(_state_dir(), exist_ok=True)
        with open(_noise_log_path(), "a", encoding="utf-8") as fh:
            fh.write(f"{now:.0f} {message}\n")
    except OSError:
        pass


def _load_linear():
    """Import linear-sync.py for its auth + graphql. Hyphen forces importlib.

    SINGLE WRITER for how this fleet talks to Linear. Reimplementing the key
    lookup or the errors-array handling here would be a second place to fix when
    Linear changes, and linear-sync.py's graphql() already knows that Linear
    returns HTTP 200 with an `errors` key on application failures.
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "linear-sync.py")
    spec = importlib.util.spec_from_file_location("kipi_linear_sync", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TEAM_QUERY = """
query($key: String!) {
  teams(filter: { key: { eq: $key } }) { nodes { id key } }
}
"""

LABELS_QUERY = """
query($teamId: String!) {
  team(id: $teamId) { labels(first: 250) { nodes { id name } } }
}
"""

LABEL_CREATE = """
mutation($input: IssueLabelCreateInput!) {
  issueLabelCreate(input: $input) { success issueLabel { id name } }
}
"""

ISSUE_CREATE = """
mutation($input: IssueCreateInput!) {
  issueCreate(input: $input) { success issue { id identifier url } }
}
"""

ISSUE_STATE_QUERY = """
query($id: String!) {
  issue(id: $id) { id identifier url state { type } }
}
"""

ISSUE_RETIRE_QUERY = """
query($id: String!) {
  issue(id: $id) { id identifier state { type } team { id } }
}
"""

COMMENT_CREATE = """
mutation($input: CommentCreateInput!) {
  commentCreate(input: $input) { success }
}
"""


def _read_state(fp: str) -> dict:
    try:
        with open(os.path.join(_state_dir(), f"{fp}.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _write_state(fp: str, data: dict) -> None:
    """Remember which ticket owns this fingerprint. Never raises.

    WRITTEN THEN RENAMED, not written in place. A reader that catches the file
    mid-truncate gets `{}` back from _read_state, decides no ticket exists, and
    opens a second permanent one -- the same duplicate this file's lock exists to
    prevent, arriving by a different door. Inside the lock that cannot happen;
    the rename is what protects the ONE path that runs without it, the bounded
    fallback in _fingerprint_lock. os.replace is atomic within a directory.
    """
    try:
        os.makedirs(_state_dir(), exist_ok=True)
        final = os.path.join(_state_dir(), f"{fp}.json")
        tmp = f"{final}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, final)
    except OSError:
        pass


# HOW LONG A SECOND CALLER WAITS FOR THE FIRST ONE'S TICKET.
#
# THIS NUMBER WAS 25 AND THAT WAS THE BUG (PR #198 review round 5, major, and
# the finding is right). The comment sized it "against the work the lock covers"
# and then picked a value SHORTER than one HTTP call's own cap. A holder that is
# slow rather than stuck outlives the wait, the waiter gives up, and the
# duplicate this whole mechanism removes comes straight back. Codex reproduced
# it: two threads, wait scaled below the request duration, creates=2.
#
# So the wait is now DERIVED, not picked. linear-sync.py:374 caps each HTTP call
# at 30s, and the locked section makes at most six of them -- issue-state, team,
# labels, label-create, label-refetch, projects, issueCreate -- so a holder doing
# genuinely slow work can legitimately take minutes. Anyone adding a query inside
# _file_alert_serialized should raise the call count here in the same change.
#
# Sizing it correctly is only half the fix, and deliberately the weaker half. The
# structural half is in file_alert: a caller that does NOT hold the lock never
# creates. That is what makes the duplicate impossible for ANY value of this
# number, instead of unlikely for a well-chosen one.
#
# A long wait cannot hang a Stop hook: slack-notify.sh caps the whole call at
# `timeout 20` and reports a failed send, which is the honest answer and still
# not a duplicate. This value governs direct callers with no outer cap.
_LINEAR_HTTP_TIMEOUT = 30      # linear-sync.py:374, urlopen(..., timeout=30)
_MAX_HTTP_CALLS_LOCKED = 6     # the queries _file_alert_serialized can make
LOCK_WAIT_SECONDS = float(os.environ.get(
    "KIPI_ALERT_LOCK_WAIT_SECONDS",
    str(_LINEAR_HTTP_TIMEOUT * _MAX_HTTP_CALLS_LOCKED)))


@contextlib.contextmanager
def _fingerprint_lock(fp: str, wait: float | None = None):
    """Serialize read-state -> create-issue -> write-state for ONE fingerprint.

    THE DEFECT (PR #198 review round 4, major). file_alert reads the fingerprint
    state, and only if it finds no open ticket does it create one. Two callers
    that reach the read before either reaches the write both see "no ticket" and
    both create. The result is two PERMANENT Linear objects for one condition,
    which is expensive in a way a duplicate log line is not: nothing collapses
    them, a human closes each by hand, and a queue that repeats itself is a queue
    people learn to skim. The heartbeat is one caller that can overlap with
    itself -- each instance is bounded at 1800s, so a wide sweep can outlive the
    gap to the next fire -- but it is not the only one: ~30 call sites across six
    repos reach this writer, and launchd fires several of their jobs on the hour.

    WHY A LOCK, over the two alternatives:

      * An idempotency key on the create would be the strongest answer, and
        Linear's IssueCreateInput has no such field. There is no server-side
        dedupe to key on, so this is ruled out by the API, not by taste.
      * A claim file (O_CREAT|O_EXCL) makes the loser give up. The loser then has
        no way to learn the winner's issue id, so it either drops its occurrence
        -- losing the count that makes a repeating alert visible as repeating --
        or files anyway, which is the bug. A lock makes the loser WAIT and then
        take the existing repeat path: one ticket, count 2. That is the behaviour
        the file already documents, restored under concurrency.

    Keyed PER FINGERPRINT, not globally. A global lock would pass the duplicate
    test above and queue every unrelated alert behind the slowest HTTP call in
    the fleet; test_alert_to_linear.py measures that two different shapes still
    proceed in parallel, so a global lock fails a test rather than shipping
    quietly.

    A FAILED ACQUIRE YIELDS False AND THE CALLER MUST NOT CREATE. The first cut
    of this yielded False and let the caller file anyway, reasoning that a
    swallowed alert is worse than a duplicate one. The reasoning holds; the
    conclusion did not. It made "no duplicates" contingent on LOCK_WAIT_SECONDS
    being longer than the slowest holder, and the value shipped was shorter than
    a single HTTP timeout (PR #198 review round 5, major, reproduced by the
    reviewer with creates=2). _file_alert_serialized's may_create gate is what
    replaced it: unlocked callers may COUNT an existing ticket, never create one,
    and an unlocked caller with nothing to count returns EXIT_FAILED with the
    message intact rather than silently dropping it.

    The lock file is never unlinked. Unlinking one is its own race: a process can
    hold the lock on an inode another process has already replaced, and then both
    are "holding the lock" on different files. They are empty, one per distinct
    alert shape, and bounded by the number of shapes the fleet can emit.
    """
    wait = LOCK_WAIT_SECONDS if wait is None else wait
    handle = None
    try:
        os.makedirs(_state_dir(), exist_ok=True)
        handle = open(os.path.join(_state_dir(), f"{fp}.lock"), "a+")
    except OSError:
        handle = None

    held = False
    if handle is not None:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.02)
    try:
        yield held
    finally:
        if handle is not None:
            if held:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                handle.close()
            except OSError:
                pass


# The fleet convention for where the skeleton sits when nothing else can say.
# Same constant voice-dna-loader.py:63 already falls back to, deliberately: two
# scripts guessing the skeleton two different ways is a derivation split waiting
# to be found. LAST rung, never first -- see _registry_path.
CANONICAL_SKELETON = os.path.join(os.path.expanduser("~"), "projects",
                                  "kipi-system")


def _registry_path() -> str:
    """instance-registry.json. KIPI_INSTANCE_REGISTRY is the test seam.

    THE REGISTRY LIVES ONLY AT THE SKELETON ROOT, AND THIS SCRIPT SHIPS TO EVERY
    INSTANCE (ASK-839, PR #191 review round 4). The fleet updater copies
    `q-system/` and nothing at the repo root, so three-levels-up from an
    INSTANCE's scripts/ named a file that is not there. `_registry_rows()` then
    returned [] and rungs 2 (repo path), 3 (label vs registry name) and 5 (own
    checkout) were dead at once -- in the instances, which is where alerts are
    raised. Measured 2026-08-15 against the live registry: 24 of 25 instances
    ship this writer, 25 of 25 lack the registry, and 8 have a basename that is
    not their board alias. The shapes: an alias that adds a brand prefix the
    directory lacks, one written as spaced prose, one that drops a prefix the
    directory keeps, and one client engagement. The live pairs stay in
    instance-registry.json and are deliberately not copied here -- this file
    ships to every instance of a PUBLIC repo, so naming them is the leak
    validate-separation Gate 1.2 exists to refuse.
    For those 8, rung 4 offers the bare directory name, no project carries it,
    and the alert files unset -- the defect this issue is about, still live in
    every instance after three rounds fixed it in the skeleton.

    A LADDER, and the first rung that EXISTS wins:

    1. The path beside this script. FIRST so a skeleton checkout always reads its
       own registry and can never be answered by a stale copy under the canonical
       home path -- including this repo's own worktrees and CI clones.
    2. The `kipi` CLI on PATH, resolved through its symlink. A derivation from
       how the CLI is actually installed, not a constant, so it is correct for a
       skeleton at any location. `shutil.which` reads PATH in-process: no
       subprocess on the never-raises alert path, the same rule
       `_common_repo_root()` follows.
    3. CANONICAL_SKELETON. This is what covers a launchd job, whose PATH carries
       no `/opt/homebrew` -- 3 of this repo's 5 plists set no PATH at all and
       inherit the minimal one, and those are alert producers.

    NO RUNG INVENTS A NAME. When every rung misses, this returns the in-place
    path so `_registry_rows()` reads nothing and the candidate list is whatever
    the caller's own label supplied. A ladder that ended in a guess would file
    every instance's alerts under one wrong project and look fixed
    (test_an_instance_with_no_registry_anywhere_invents_nothing).
    """
    env = os.environ.get("KIPI_INSTANCE_REGISTRY")
    if env:
        return env
    here = os.path.dirname(os.path.abspath(__file__))
    in_place = os.path.join(here, "..", "..", "..", "instance-registry.json")
    candidates = [in_place]
    try:
        cli = shutil.which("kipi")
        if cli:
            candidates.append(os.path.join(
                os.path.dirname(os.path.realpath(cli)), "instance-registry.json"))
    except OSError:
        pass
    candidates.append(os.path.join(CANONICAL_SKELETON, "instance-registry.json"))
    for candidate in candidates:
        try:
            if os.path.isfile(candidate):
                return candidate
        except OSError:
            continue
    return in_place


def _registry_rows() -> list:
    """Every registry row, or [] when it cannot be read. Never raises.

    THE SKELETON IS A ROW TOO, and reading only `instances` dropped it (ASK-839,
    PR #191 review round 3). The skeleton is not an instance: it is the
    registry's own top-level `skeleton` key, and it is the checkout this script
    LIVES in and the fleet's single biggest alert producer. Both rungs that
    search these rows -- the repo path (2) and this script's own checkout (5) --
    were therefore dead for it, so an alert raised from kipi-system or any of its
    worktrees resolved to no project at all unless its bare `[label]` happened to
    name a board project.

    Measured on the live board 2026-08-15, 82 open alert tickets: 22 labelled `/`
    (a cwd with no repo, so nothing is exported and no label resolves -- rung 5
    is their only cover) and 18 labelled with a kipi-system worktree directory,
    whose --git-common-dir path is the skeleton -- rung 2. 40 of 82 had no live
    rung.

    `standalone` rows stay out on purpose rather than by oversight: they carry
    `has_skeleton: false`, so they ship no slack-notify.sh and cannot reach this
    code path at all. Adding them would lengthen the candidate list with names no
    alert can ever arrive under.
    """
    try:
        with open(_registry_path(), encoding="utf-8") as fh:
            reg = json.load(fh)
    except (OSError, ValueError):
        return []
    if not isinstance(reg, dict):
        entries = reg
        return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
    entries = reg.get("instances", reg)
    rows = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
    skeleton = reg.get("skeleton")
    if isinstance(skeleton, dict) and skeleton.get("path"):
        # Tagged rather than positional so a caller can ask "which row is the
        # skeleton" without counting on it being first.
        rows = [dict(skeleton, is_skeleton=True)] + rows
    return rows


# ASK-458: a registry row's board name has ONE derivation,
# linear_registry.linear_project; a retyped copy agrees the day it is written
# and then drifts (ASK-729, ASK-840). Loaded by explicit path beside this file,
# at import, so a missing module fails loudly here and never inside a guarded
# call (PR #1040 r1), and no sys.path entry can pick up another copy.
def _load_linear_registry():
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("linear_registry", os.path.join(os.path.dirname(os.path.abspath(__file__)), "linear_registry.py"))
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    return _mod


linear_registry = _load_linear_registry()


def _linear_project_of(entry: dict) -> str:
    """The name this row carries ON THE BOARD.

    THE ALIAS IS A FIELD, NOT A GUESS -- the same rule linear-worker.sh applies
    (ASK-840), and the same order: explicit `linear_project` first, `name`
    second. Deriving the board name from the directory is what produced that bug,
    and a smarter derivation would only move the day it breaks. Measured on the
    live board 2026-08-15: of the 81 unset alert tickets, only 33 carried a
    `[label]` prefix that is an exact project name.
    """
    return linear_registry.linear_project(entry)  # ASK-458: delegate, never retype


def project_candidates(message: str) -> list[str]:
    """Board-project names to try for this alert, best evidence FIRST.

    A LIST, not one answer, and that is the load-bearing part. The first cut
    returned a single name and the `[/]` case proved it wrong immediately: 22 of
    the 81 unset tickets carry the prefix `[/]` (a cwd of `/`), and another 16
    carry a worktree directory (`.wt-ask791`, `kipi-wt-ask729`, `cleanmain`).
    Each of those is a plausible-looking label that matches no project, so
    returning it as THE answer filed the ticket unset all over again while
    looking like a fix. Returning candidates lets an unresolvable label fall
    through to the fallback instead of consuming the decision.

    1. KIPI_ALERT_PROJECT -- an explicit statement by the caller.
    2. The repo PATH the alert was raised from, through the registry. This is the
       only rung that survives a worktree or a renamed directory, which is why
       slack-notify.sh resolves the path rather than passing its own label.
    3. The `[label]` prefix matched against a registry row's own name. Covers a
       caller that set KIPI_INSTANCE_NAME but no path.
    4. The `[label]` prefix taken at face value, resolved case-insensitively
       against the board later (`cole-gtm` is `cole-GTM` there).
    5. The checkout THIS SCRIPT runs from. 22 of the 81 unset tickets were raised
       from a cwd of `/` with no repo at all; the code that raised them still ran
       out of a registered checkout, so this is a derivation and not an invention.
    """
    out: list[str] = []

    def offer(name: str) -> None:
        name = (name or "").strip()
        if name and name not in out:
            out.append(name)

    offer(os.environ.get("KIPI_ALERT_PROJECT") or "")

    rows = _registry_rows()
    path = (os.environ.get("KIPI_ALERT_REPO_PATH") or "").strip()
    if path:
        try:
            want = os.path.realpath(path)
        except OSError:
            want = ""
        for row in rows:
            row_path = row.get("path")
            if not row_path:
                continue
            try:
                if want and os.path.realpath(row_path) == want:
                    offer(_linear_project_of(row))
            except OSError:
                continue

    match = re.match(r"^\[([^\]]+)\]", message.strip())
    label = (match.group(1).strip() if match else "")
    if label:
        for row in rows:
            if (row.get("name") or "").strip().lower() == label.lower():
                offer(_linear_project_of(row))
        offer(label)

    offer(os.environ.get("KIPI_ALERT_FALLBACK_PROJECT") or "")
    offer(_own_checkout_project(rows))
    return out


def _own_checkout_root() -> str:
    """The directory three levels up from this scripts/ dir. The test seam for
    the rung below, so a worktree layout can be exercised without one."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "..", "..", "..")


def _common_repo_root(root: str) -> str:
    """`root`, or the repo it is a linked worktree OF.

    A worktree is never its own registry row, and the fleet's agents all run in
    one -- 18 of the 82 live alert tickets on 2026-08-15 were labelled with a
    worktree directory. Without this, rung 5 misses in exactly the checkouts that
    raise the most alerts.

    Read from the `.git` FILE rather than shelled out to `git rev-parse
    --git-common-dir`: this function is on the never-raises alert path, where a
    subprocess is a new way to lose the ticket, and the file is the same fact.
    slack-notify.sh does shell out, and that is not a second derivation of one
    value -- it answers a different question (the repo the CALLER was in) at a
    point where git is already required.
    """
    try:
        with open(os.path.join(root, ".git"), encoding="utf-8") as fh:
            head = fh.read(4096).strip()
    except (OSError, ValueError):
        return root
    if not head.startswith("gitdir:"):
        return root
    gitdir = head.split(":", 1)[1].strip()
    marker = os.path.join(".git", "worktrees")
    if marker not in gitdir:
        return root
    common = gitdir.split(marker)[0]
    return common or root


def _own_checkout_project(rows: list) -> str:
    """The board project of the checkout THIS SCRIPT lives in.

    The last rung, and a derivation rather than a guess: an alert raised from a
    cwd of `/` still came from code executing out of a registered checkout, and
    that checkout is the one honest thing left to say about its origin.

    It is also the ONLY rung covering the 22 `[/]` tickets, since no path is
    exported and no label resolves for them. KIPI_ALERT_FALLBACK_PROJECT is not
    that cover: nothing in this repo sets it (one reader, no writer), so a case
    that supplies it by hand is testing an invention.
    """
    try:
        root = os.path.realpath(_common_repo_root(_own_checkout_root()))
    except OSError:
        return ""
    for row in rows:
        row_path = row.get("path")
        if not row_path:
            continue
        try:
            if os.path.realpath(row_path) == root:
                return _linear_project_of(row)
        except OSError:
            continue
    return ""


# This file already keeps its own copies of TEAM_QUERY and LABELS_QUERY rather
# than reaching into linear-sync for them, and this follows that shape. Reaching
# for `ln.TEAM_PROJECTS_QUERY` was tried first and failed silently in exactly the
# way this path must never fail: the attribute read sits inside the never-raises
# try, so a stub without that constant returned "no project" instead of erroring,
# and the reproducer stayed red with the fix already in place.
PROJECTS_QUERY = """
query($teamId: String!) {
  team(id: $teamId) { projects(first: 250) { nodes { id name } } }
}
"""


def _project_id_for(ln, team_id: str, names: list) -> str | None:
    """First of `names` that resolves to a board project id, or None.

    Matched case-insensitively on purpose: registry names and board names differ
    only by case for real rows (`cole-gtm` vs `cole-GTM`), and a case-sensitive
    compare would file those tickets unset -- the exact defect being fixed.

    NEVER RAISES, for the same reason _owner_label_id does not: a ticket with no
    project is worth far more than a dropped alert. The alert path exists because
    a swallowed alert is the worst outcome available here.
    """
    if not names:
        return None
    try:
        team = (ln.graphql(PROJECTS_QUERY, {"teamId": team_id}) or {}).get("team") or {}
        nodes = ((team.get("projects") or {}).get("nodes")) or []
    except Exception:
        return None
    by_lower = {}
    for node in nodes:
        key = (node.get("name") or "").strip().lower()
        if key and key not in by_lower:
            by_lower[key] = node.get("id")
    for name in names:
        found = by_lower.get(name.strip().lower())
        if found:
            return found
    return None


def _label_ids(ln, team_id: str, wanted: list, missing: list | None = None) -> list:
    """Ids for `wanted` label names, creating any the team lacks.

    `missing` is an optional out-list: names that could not be resolved are
    appended to it, so a caller can report a degraded file without this
    function changing its return shape or gaining the power to block.

    ONE ROUND TRIP FOR ALL OF THEM, not one per label. The previous shape took a
    single name and did its own LABELS_QUERY; adding `needs-triage` beside
    `owner:sana` by copying it would have doubled the query count on the alert
    path for no new information, and given two places to fix when Linear changes.

    A missing label must never cost the ticket: an alert filed with no label is
    still an alert Sana can find, whereas raising here would drop it entirely.
    That is also why this returns the ids it DID resolve rather than all-or-
    nothing -- losing the `needs-triage` mark is a worse board, losing the ticket
    is a lost alert, and those are not the same size of mistake.

    Names are compared lowercased because that is how the previous single-label
    version compared, and `owner:sana` on the live board is stored lowercase.
    """
    found: dict = {}
    try:
        team = (ln.graphql(LABELS_QUERY, {"teamId": team_id}) or {}).get("team") or {}
        for node in ((team.get("labels") or {}).get("nodes") or []):
            name = (node.get("name") or "").lower()
            if name in wanted and name not in found:
                found[name] = node.get("id")
    except Exception as exc:
        # THE EARLY RETURN MUST STILL REPORT, and this one did not. The round-4
        # fix taught the per-label create path to record an unresolved name, so
        # a lost-then-unrecoverable label reached the caller's `[DEGRADED: ...]`
        # suffix. This branch -- the LABELS_QUERY itself failing -- kept its
        # original bare `return []` and skipped both out-lists, so a labels
        # endpoint timeout filed a ticket with NO labels at all, exit 0, and a
        # result line reading `filed ASK-9` with nothing to distinguish it from
        # a fully-labelled file. Reproduced on the PR head: degraded_visible=
        # False, labelIds absent (Codex major round 5, PR #204).
        #
        # Same posture as every other failure here: never block the alert, never
        # let the failure be silent. Nothing is resolvable when the read failed,
        # so every wanted name is unresolved.
        for name in wanted:
            _warn_label_unresolved(name, exc)
        if missing is not None:
            missing.extend(wanted)
        return []

    for name in wanted:
        if name in found:
            continue
        # Created one at a time and each in its own try: a team that already has
        # `owner:sana` but not `needs-triage` must still come away with the id it
        # did have. A single try around the whole loop would throw away a
        # resolved id because a LATER create failed.
        try:
            payload = {"name": name, "teamId": team_id}
            if name == TRIAGE_LABEL:
                payload["description"] = TRIAGE_LABEL_DESCRIPTION
            made = ln.graphql(LABEL_CREATE, {"input": payload})
            new_id = (((made or {}).get("issueLabelCreate") or {})
                      .get("issueLabel") or {}).get("id")
            if new_id:
                found[name] = new_id
        except Exception as exc:
            # LOSING THE CREATE RACE IS NOT THE SAME AS HAVING NO LABEL. Two
            # filers running at once both read the team before either created
            # `needs-triage`; the loser's create fails because the label now
            # EXISTS, and dropping the name here filed that ticket unmarked and
            # invisible to the health script -- the failure mode being silent is
            # what made it worth a fix (Codex major, PR #204).
            #
            # The recheck is a refetch, not a parse of Linear's error prose: the
            # question "does this label exist now" is answerable directly, and
            # an answer beats matching a message string this fleet has never
            # measured. A create that failed for any OTHER reason finds nothing
            # and falls through to the old behaviour unchanged.
            existing = _refetch_label_id(ln, team_id, name)
            if existing:
                found[name] = existing
                continue
            # The refetch answered "still absent", so this was NOT a lost create
            # race -- it is a real failure (a permission error looks exactly like
            # this). Still never raises, per the rule above; it gets said out
            # loud instead.
            _warn_label_unresolved(name, exc)
            continue

    if missing is not None:
        missing.extend(n for n in wanted if n not in found)
    return [found[n] for n in wanted if n in found]


def _warn_label_unresolved(name: str, exc: Exception) -> None:
    """Say out loud that a label could not be attached. Never raises.

    THE ALERT STILL GOES OUT. This file's standing posture is that a secondary
    failure must never cost the primary alert, because a dropped alert is worse
    than an unlabelled one. But "never blocks" had quietly become "never
    observable": a create that failed for a REAL reason (a permission error,
    not a lost create race) refetched nothing, dropped the name, and the run
    still reported `filed ASK-9` with no hint the mark was missing.
    `needs-triage` is the field the entire ASK-882 queue measurement reads, so
    losing it silently makes the queue depth quietly WRONG rather than loudly
    broken -- a monitor that undercounts is worse than one that errors
    (Codex major round 4, PR #204).
    """
    print(f"alert-to-linear: WARNING could not attach the {name!r} label "
          f"({exc}). The ticket is still being filed. While {TRIAGE_LABEL!r} "
          f"is missing, the triage-queue measurement undercounts this ticket "
          f"and it needs backfilling by hand.", file=sys.stderr)


def _refetch_label_id(ln, team_id: str, name: str) -> str | None:
    """The team's id for `name`, read fresh. None when it is still absent.

    Its own function so the create loop keeps one level of nesting, and so the
    "never let a lookup cost the ticket" rule holds here too: this runs on a
    path that is ALREADY failing, so it swallows and returns None rather than
    turning a missing label into a lost alert.
    """
    try:
        team = (ln.graphql(LABELS_QUERY, {"teamId": team_id}) or {}).get("team") or {}
    except Exception:
        return None
    for node in ((team.get("labels") or {}).get("nodes") or []):
        if (node.get("name") or "").lower() == name.lower():
            return node.get("id")
    return None


# A FAILED CREATE IS QUEUED, NOT DROPPED (ASK-2848 sweep, 2026-10-22).
#
# Five alerts failed their create on 10-20 and 10-21 with HTTP 401, and more
# with read timeouts, a TLS handshake timeout and a connection reset (one from
# content-engine at 07:50 PT on 10-22). Each printed "NOT filed" into a job log
# and was never retried, so the condition it reported reached nobody.
#
# THE QUEUE IS THE FLEET'S EXISTING ONE, not a second: linear-queue.py, whose
# append_op is that file's only writer and whose pending entries /linear-drain
# already reads. Entries carry source=alert-to-linear and the full message, so
# this script can replay them through file_alert (same fingerprint dedup, same
# labels, same project routing) and a human drain still sees a title and body.
ALERT_QUEUE_SOURCE = "alert-to-linear"

# ONE retry per run, after this run's own alert filed. slack-notify.sh caps the
# whole call at `timeout 20`, and one create is up to six HTTP calls, so
# draining more inside that budget risks the caller seeing a timeout for an
# alert that did file. Alerts fire many times a day, so the queue still empties.
DRAIN_PER_RUN = 1

# A queued alert Linear refuses this many times stops being retried and is
# escalated once as its own small alert (PR #546 review, finding 1). Before the
# cap existed, one refused entry sat at the head of a FIFO drain and every alert
# queued behind it was unreachable, while each failed retry was a stdout line
# with exit 0. The entry stays pending so /linear-drain can still reach it.
RETRY_CAP = 5

# What a FILED replay's line looks like: the create path's "filed ASK-n" or the
# repeat path's "repeat #k on ASK-n". EXIT_OK alone is not "filed": the
# sustained-failure rule returns EXIT_OK with "NOT filed", and draining on it
# discarded the alert (PR #546 review, finding 3). The identifier in the line is
# the ticket this replay actually landed on.
_FILED_LINE = re.compile(r"^(?:filed|repeat #\d+ on) ([A-Z][A-Z0-9]*-\d+)\b")
# A queued alert that lands on the budget digest was HANDLED: it is on the
# digest ticket. Scoring it as a failed retry burned RETRY_CAP on a flood day
# and retired the entry for good (PR #934 review round 1, finding 2).
_DIGESTED_LINE = re.compile(r"^digested\b")
# THE TICKET A CALLER MAY RECORD for its alert: its own, a counted repeat, or
# the digest it was put on. pr-owner records this to send one alert per failed
# write; reading only _FILED_LINE, a digested alert named nothing and pr-owner
# re-asked every hour (PR #934 CI, test-pr-owner-contract P52). _FILED_LINE
# stays narrower on purpose: it is what proves Linear answered (file_and_drain)
# and what a drain adopts as a shape's own ticket, and neither may be the digest.
_TICKET_LINE = re.compile(
    r"^(?:filed|repeat #\d+ on|digested into) ([A-Z][A-Z0-9]*-\d+)\b")


def ticket_named(line: str) -> str:
    """The ticket this sink line names for its alert, or ""."""
    m = _TICKET_LINE.match(line or "")
    return m.group(1) if m else ""

# A Linear identifier, as /linear-drain's mark-drained records it.
_IDENTIFIER = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")


def _alert_queue_path() -> str | None:
    """Where a failed create is queued, or None when it must not be.

    Default: `.linear-queue.jsonl` at the root of the checkout this script runs
    from, the same file linear-queue.py and /linear-drain use for that repo.

    NONE FOR ANY FIXTURE RUN, unless the run names its own queue. A fixture
    message on the real queue is not a stray line: the next good run replays it
    and files a REAL ticket, which is ASK-635 arriving through a new door. So
    pytest, a fake Linear URL (the bash exit-contract suite), or a redirected
    state dir (the race test's children) all resolve to no queue at all.
    """
    explicit = os.environ.get("KIPI_LINEAR_QUEUE")
    if explicit:
        return explicit
    if (os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("KIPI_LINEAR_API_URL")
            or _state_dir() != _default_state_dir()):
        return None
    try:
        root = os.path.realpath(_common_repo_root(_own_checkout_root()))
    except OSError:
        return None
    return os.path.join(root, ".linear-queue.jsonl")


def _load_queue():
    """linear-queue.py, pointed at _alert_queue_path(), or None. Never raises.

    A fresh module object per call, so overriding its queue_path touches no
    other user of that file and needs no process-wide env change.
    """
    path = _alert_queue_path()
    if not path:
        return None
    try:
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "linear-queue.py")
        spec = importlib.util.spec_from_file_location("kipi_linear_queue", src)
        if spec is None or spec.loader is None:
            return None
        queue = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(queue)
    except Exception:
        return None
    queue.queue_path = lambda: path
    return queue


# What a caller states about where its alert belongs, kept on the queue entry.
_CALLER_FACTS = {"project": "KIPI_ALERT_PROJECT", "repo_path": "KIPI_ALERT_REPO_PATH"}


@contextlib.contextmanager
def _stated_by(facts: dict):
    """Only `facts` hold inside, never what the alert that runs the drain stated:
    a case of chief retried under a kipi-system alert landed in kipi-system."""
    mine = {v: os.environ.pop(v, None) for v in _CALLER_FACTS.values()}
    os.environ.update({v: facts[k] for k, v in _CALLER_FACTS.items() if facts.get(k)})
    try:
        yield
    finally:
        for var, value in mine.items():
            os.environ.pop(var, None)
            if value is not None:
                os.environ[var] = value


def _queue_for_retry(message: str, fp: str, reason: str) -> tuple[str | None, str]:
    """Queue a failed create. Returns (key, note); key is None if not queued.

    ONE PENDING ENTRY PER SHAPE. Callers hold this fingerprint's lock, so the
    check and the append cannot interleave with another create of the same
    shape. Four failures during one outage replay as one create; four entries
    would replay as one create plus three repeats.
    """
    queue = _load_queue()
    if queue is None:
        return None, "no queue for this run"
    try:
        for item in queue.pending_items():
            if (item.get("source") == ALERT_QUEUE_SOURCE
                    and item.get("fingerprint") == fp):
                tries = sum(1 for op in queue.read_ops()
                            if op.get("op") == "retry_failed"
                            and op.get("key") == item["key"])
                if tries >= RETRY_CAP:
                    return item["key"], "past retry cap"
                return item["key"], "already queued"
        key = f"alert/{fp}/{int(time.time())}"
        repo = (project_candidates(message) or [ALERT_QUEUE_SOURCE])[0]
        ok = queue.append_op({
            "op": "add", "key": key, "repo": repo, "kind": "issue",
            "title": title_for(message),
            # BOTH markers. kipi-key is the one /linear-drain's remote guard
            # matches on, so a stale or parallel manual drain finds the issue it
            # already made (Codex P2, PR #546). The fingerprint marker is the
            # one this script's own tickets carry.
            "note": (f"Alert whose Linear create failed ({reason}).\n\n"
                     f"```\n{message}\n```\n\n"
                     f"<!-- kipi-key: {key} -->\n"
                     f"<!-- kipi-alert-fingerprint: {fp} -->"),
            "state": "Backlog", "source": ALERT_QUEUE_SOURCE,
            "message": message, "fingerprint": fp, "reason": reason,
            **{k: os.environ.get(v, "") for k, v in _CALLER_FACTS.items()},
        })
    except Exception as exc:
        return None, f"queue write failed ({exc})"
    return (key, "queued") if ok else (None, "queue write failed")


def _alert_description(message: str, fp: str) -> str:
    """The ticket body. One builder, so the consumer pre-check in file_alert
    judges the same bytes the create sends."""
    body = (
        f"Filed automatically by the fleet alert path. The founder is not "
        f"paged for these.\n\n```\n{message}\n```\n\n"
        f"Repeats of this same alert will be counted on THIS ticket rather "
        f"than opening new ones. If it recurs after you close it, that is a "
        f"fresh ticket and a real recurrence.\n\n"
        f"<!-- kipi-alert-fingerprint: {fp} -->"
    )
    return _keyed_body(body, message) if _KEYED.search(message) else body


def _gate():
    spec = importlib.util.spec_from_file_location(
        "exec_ticket_gate", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         "exec_ticket_gate.py"))
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    return gate


def no_consumer(message: str, fp: str = "") -> str:
    """'' when this alert has a consumer and an action, else the refusal.

    RULE-2026-12-13-CONSUMER (ASK-7043). Asked BEFORE the fingerprint lock, the
    key lookup and the repeat path: a disk-low alert has nobody to work it, so
    it opens no ticket and comments on none. The same consumer_verdict() runs
    again inside ensure() at the create, so the two cannot disagree.
    """
    v = _gate().consumer_verdict(title_for(message), _alert_description(message, fp),
                                 os.path.abspath(__file__))
    if not v["ok"]:
        return "; ".join(v["reasons"])
    try:
        return no_builder_target(message, fp)
    except Exception as exc:
        # PR #1405 review r1, major: a crash here must not read as a refusal or
        # kill intake. Fail toward filing, said on stderr so the job log shows it:
        # a broken second gate must not mute the fleet (the queue-depth rule).
        print(f"alert-to-linear: builder-target check failed ({exc.__class__.__name__}: {exc}); "
              f"judged on the consumer verdict alone", file=sys.stderr)
        return ""


# RULE-2026-12-21-NOUNBUILDABLE (founder, 2026-12-21, by voice): "I don't want
# any tickets. Created that can't work. Uh, that no builder can fix."
#
# why: the consumer check above proves the ROW names a consumer and an action,
# and this row's action ("fixes the code path the alert names") is true only
# when the alert names one. Measured 2026-12-22 (PR #1416, the verifier's replay
# of 270 alert tickets since 2026-12-08, spillover aside, 27 of them ended in a
# merged PR): this gate refuses 30, 18 of them already refused on origin/main;
# the 12 this rule adds ended in 0 merged PRs. (r5 counted 250 and 12: its pull
# capped descriptions at 3000 characters and keyed on the fingerprint marker,
# and dropped 58 alert tickets.) A job, an exception, a file, a commit or PR, a fleet command, or
# the emitter's own script is something a builder changes; a sentence is not.
# The check that can fail is the caller's own: the fingerprint repeat counter
# (ALERT_CHECK_HINT). Exempt classes still file (security, data loss, a red
# main, the model-gate cap): those are pages through any gate by decision.
_JOB = re.compile(r"\b(?:com|io)\.[a-z0-9][\w-]*\.[\w.-]+\b")
_EXCEPTION = re.compile(r"\bTraceback\b|\b[A-Z]\w*(?:Error|Exception)\b")
# r5: a commit or a PR is a git object a builder works (ASK-6878 named commit
# e029c5e8 and PR #1011, and ended in merged PR #1095). A bare hex word is not
# enough: the word "commit"/"sha" or "PR #" must name it.
_GIT_OBJECT = re.compile(r"\b(?:commit|sha)\s+[0-9a-f]{7,40}\b|\bPR\s+#\d+\b", re.I)
# r5: a fleet command the line tells a builder to run (ASK-7827: "Fix: python3 -m
# chief.agent probe-cli") is code by name, the way a file path is.
_COMMAND = re.compile(r"\bpython3?\s+-m\s+[a-z_][\w.]*")


def builder_targets(message: str) -> list:
    """What in this line a builder would change: the code signals the
    exec-ticket gate already reads (_exec_shape, ASK-6861), plus a launchd job
    label or an exception. [] when it names none."""
    g = _gate()
    got = g._signals(g._CODE, g._URL.sub(" ", message or ""))
    if _JOB.search(message or ""):
        got.append("job")
    if _EXCEPTION.search(message or ""):
        got.append("exception")
    if _GIT_OBJECT.search(message or ""):
        got.append("git object")
    if _COMMAND.search(message or ""):
        got.append("command")
    return got


_HERE_SCRIPTS = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE_SCRIPTS, "..", "..", ".."))


def _fleet_stems() -> set:
    """Script names (no extension) a builder of this checkout can change."""
    out = set()
    for d in (_HERE_SCRIPTS, _ROOT):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        out.update(os.path.splitext(n)[0] for n in names if n.endswith((".py", ".sh")))
    return out


def emitter_target(message: str, emitters: dict | None = None) -> str:
    """The fleet script that raised this alert, or ''.

    PR #1405 second seat, major: fleet stop-pages ("kipi dispatch: paused --
    this checkout is behind origin/main", "pr-owner: ... decision", "critical-
    stall (ASK-7452): ...") name no path, yet their emitter IS the file a
    builder changes. The detector name resolves to that emitter: the registry's
    `emitters` map first (names that are not file names, such as "reviewer"),
    then a script whose name the detector spells ("kipi dispatch" ->
    kipi-dispatch.sh, "critical-stall" -> critical-stall-alarm.py). A single
    word counts only as a whole file name, so "kipi" alone matches nothing.
    """
    det = alert_detector(message)
    for name, path in (emitters or {}).items():
        if det == name or det.startswith(name + " "):
            return path
    stems = _fleet_stems()
    words = det.split()
    for k in range(len(words), 0, -1):
        slug = "-".join(words[:k]).strip("-")
        if not slug:
            continue
        if slug in stems or ("-" in slug and any(s.startswith(slug + "-") for s in stems)):
            return slug
    return ""


# PR #1405 r5 (ASK-7789): the r4 gate refused ASK-7106 ("Fleet learning ...
# propagate FAILED", 12 PRs attached) and ASK-6878 (merged PR #1095). It knew an
# emitter only by a script NAMED like the detector, in this checkout, so every
# line a consulting or chief script raises read as "no fleet script". The
# emitter is found by its own words instead: a non-test .py/.sh in a fleet repo
# that holds a phrase of the line. Fails toward filing, the same direction as a
# crash in this check.
_PHRASE = re.compile(r"[A-Za-z][A-Za-z'\-]*(?: [A-Za-z][A-Za-z'\-]*)+")
_source_cache: dict = {}


def _source_phrases(message: str) -> list:
    """Word runs from the line's head that only an emitter's literal would hold:
    3+ words, or 2 words of 14+ characters ("Fleet learning")."""
    body = _INSTANCE_PREFIX.sub("", message or "")[:160]
    out = []
    for m in _PHRASE.finditer(body):
        p, n = m.group(0), len(m.group(0).split())
        if n >= 3 or (n == 2 and len(p) >= 14):
            out.append(p)
    return out[:4]


def _emitter_roots(extra=None) -> list:
    """The fleet repos whose scripts can raise an alert: this checkout, the
    alert's own repo, every registry row (skeleton and instances), and the
    registry's `emitter_repos` (repos with no row, such as chief).
    KIPI_EMITTER_ROOTS replaces the list (the test seam)."""
    env = os.environ.get("KIPI_EMITTER_ROOTS")
    if env is not None:
        return [p for p in env.split(os.pathsep) if p]
    out = [_ROOT, (os.environ.get("KIPI_ALERT_REPO_PATH") or "").strip()]
    out += [str(r.get("path") or "") for r in _registry_rows()]
    out += [os.path.expanduser(str(p)) for p in (extra or [])]
    seen, roots = set(), []
    for p in out:
        if p and p not in seen:
            seen.add(p); roots.append(p)
    return roots


_SEARCH_FAILED = "emitter search failed"


def source_emitter(message: str, extra=None) -> str:
    """The fleet script whose source holds this line's words, or ''.

    A search that could not run returns a non-empty marker, so the line files.
    PR #1416 verifier, medium: r5 read a git grep error, a timeout, or a list
    of roots none of which exists as "no emitter", so with
    KIPI_EMITTER_ROOTS=/nonexistent-root the real ASK-7106 line (merged PR
    #1232) was refused. A broken search must not mute a buildable alert.
    One missing root among readable ones is skipped: a registry row whose
    checkout moved must not open the gate for every line."""
    phrases = _source_phrases(message)
    if not phrases:
        return ""
    roots = _emitter_roots(extra)
    searched, failed = 0, []
    for root in roots:
        key = (root, tuple(phrases))
        if key not in _source_cache:
            if not os.path.isdir(root):
                _source_cache[key] = None
            else:
                args = ["git", "-C", root, "grep", "-l", "-F", "-I"]
                for p in phrases:
                    args += ["-e", p]
                args += ["--", "*.py", "*.sh", ":(exclude)*test*", ":(exclude)*fixture*"]
                try:
                    r = subprocess.run(args, capture_output=True, text=True, timeout=10)
                    # git grep: 0 a hit, 1 no hit, anything else the search broke.
                    if r.returncode == 0:
                        hit = (r.stdout.splitlines() or [""])[0]
                        _source_cache[key] = os.path.join(root, hit) if hit else ""
                    elif r.returncode == 1:
                        _source_cache[key] = ""
                    else:
                        _source_cache[key] = f"{_SEARCH_FAILED} in {root} (git grep exit {r.returncode})"
                except (OSError, subprocess.SubprocessError) as exc:
                    _source_cache[key] = f"{_SEARCH_FAILED} in {root} ({exc.__class__.__name__})"
        got = _source_cache[key]
        if got is None:
            continue
        searched += 1
        if got.startswith(_SEARCH_FAILED):
            failed.append(got)
        elif got:
            return got
    if failed or (roots and not searched):
        why = "; ".join(failed) or f"{_SEARCH_FAILED}: no emitter root exists ({', '.join(roots)})"
        print(f"alert-to-linear: {why}; filing, not refusing", file=sys.stderr)
        return why
    return ""


def no_builder_target(message: str, fp: str = "") -> str:
    """'' when a builder has something to change for this alert, else why not."""
    r = _gate().route(os.path.abspath(__file__),
                      f"{title_for(message)}\n{_alert_description(message, fp)}") or {}
    if r.get("route"):
        # A route that sends work names the file its builder changes; the
        # registry lint holds that at CI, and this holds a copy that skipped it.
        if r.get("consumer") and not r.get("builds"):
            return (f"no builder target: route {r['route']} names a consumer but no `builds` "
                    f"file (RULE-2026-12-21-NOUNBUILDABLE)")
        return ""
    if r.get("builds") != "named-in-message" or budget_class(message) != "budgeted":
        return ""
    if (builder_targets(message) or emitter_target(message, r.get("emitters"))
            or source_emitter(message, r.get("emitter_repos"))):
        return ""
    return ("no builder target: the alert names no file, script, function, launchd job, "
            "exception, commit, PR or command a builder would change, and no fleet script "
            "raised it "
            "(RULE-2026-12-21-NOUNBUILDABLE)")


def _exec_shape(title: str, description: str, check_hint: str) -> str:
    """The execution-ticket check every filer runs before a create (ASK-6861).

    One rule, owned by exec_ticket_gate.py and loaded by path, so this filer and
    the PreToolUse hook on mcp__linear__save_issue cannot drift. An alert is a
    defect report, so it is filed even when it names no code path (marked for
    triage instead); a plan-shaped title raises PlanTicketRefused and the
    caller records the create as failed, never silently dropped.
    """
    return _gate().ensure(title, description, check_hint=check_hint, defect=True,
                          caller=os.path.abspath(__file__))


ALERT_CHECK_HINT = ("after the fix merges, this alert's fingerprint does not fire again; "
                    "alert-to-linear.py counts every repeat as a comment on this ticket.")


def _create_failed(message: str, fp: str, reason: str) -> tuple[int, str]:
    """EXIT_FAILED with the message intact, and the alert queued for retry.

    A drain's own failed replay lands here too and adds nothing: its entry is
    still pending, so _queue_for_retry answers "already queued".
    """
    key, note = _queue_for_retry(message, fp, reason)
    if key and note == "past retry cap":
        # No drain will attempt this entry again (PR #546 review round 2,
        # finding 3), so the line must not promise a retry.
        return EXIT_FAILED, (f"{reason}; NOT filed, {key} is past its retry cap "
                             f"and left for /linear-drain: {message}")
    if key:
        return EXIT_FAILED, (f"{reason}; NOT filed, queued for retry as {key}: "
                             f"{message}")
    return EXIT_FAILED, f"{reason}; NOT filed, NOT queued ({note}): {message}"


def _append_op(queue, rec: dict) -> None:
    """linear-queue's single writer, never raising on this path."""
    try:
        queue.append_op(rec)
    except Exception:
        pass


def _drained_identifier(fp: str) -> str | None:
    """The ticket a drain recorded for this alert shape, or None.

    THE SECOND CONSUMER (PR #546 review finding 2, Codex P1). /linear-drain
    creates a queued alert's issue over MCP and runs `mark-drained --identifier`,
    and never writes this script's fingerprint state. Without this read, the
    next firing of the shape saw no ticket and opened a duplicate permanent one.
    Every drain, manual or automatic, records the identifier, so this is read
    from the queue rather than requiring the other consumer to know our cache.
    """
    queue = _load_queue()
    if queue is None:
        return None
    try:
        ops = queue.read_ops()
    except Exception:
        return None
    prefix = f"alert/{fp}/"
    found = None
    for op in ops:
        if op.get("op") == "drain" and str(op.get("key", "")).startswith(prefix):
            ident = str(op.get("identifier") or "")
            if _IDENTIFIER.match(ident):
                found = ident
    return found


def drain_queued_alerts(limit: int = DRAIN_PER_RUN,
                        now: float | None = None) -> list[tuple[bool, str]]:
    """Retry queued alerts through file_alert. One (filed, line) per attempt.

    Never raises. Order is fewest failed retries first, then oldest, so an
    entry Linear keeps refusing sinks behind fresh ones instead of blocking
    them. Stops at the first retry that does not file: Linear may be failing
    again, and the rest of the queue only lengthens the caller's run. A failed
    replay finds its own entry still pending and adds no second one.

    No extra lock: file_alert takes the fingerprint lock, so two drainers that
    pick the same entry produce one ticket and one repeat, never two tickets.
    """
    queue = _load_queue()
    if queue is None:
        return []
    try:
        failed: dict = {}
        for op in queue.read_ops():
            if op.get("op") == "retry_failed":
                failed[op["key"]] = failed.get(op["key"], 0) + 1
        items = [i for i in queue.pending_items()
                 if i.get("source") == ALERT_QUEUE_SOURCE and i.get("message")
                 and failed.get(i["key"], 0) < RETRY_CAP]
    except Exception:
        return []
    items.sort(key=lambda i: (failed.get(i["key"], 0), str(i.get("ts", ""))))

    out: list[tuple[bool, str]] = []
    for item in items[:max(0, limit)]:
        key = item["key"]
        # An entry from before it kept the facts has its best candidate in `repo`.
        facts = item if "project" in item else {"project": item.get("repo")}
        try:
            with _stated_by(facts):
                code, line = file_alert(item["message"], now=now)
        except Exception as exc:
            code, line = EXIT_FAILED, f"unexpected {exc!r}"
        filed = _FILED_LINE.match(line) if code == EXIT_OK else None
        if filed:
            _append_op(queue, {"op": "drain", "key": key,
                               "identifier": filed.group(1)})
            out.append((True, f"retried {key}: {line}"))
            continue
        if code == EXIT_OK and _DIGESTED_LINE.match(line):
            # "digested" is not an identifier, so _drained_identifier never
            # adopts the digest ticket as this shape's own ticket.
            _append_op(queue, {"op": "drain", "key": key,
                               "identifier": "digested"})
            out.append((True, f"retried {key}: {line}"))
            continue
        tries = failed.get(key, 0) + 1
        _append_op(queue, {"op": "retry_failed", "key": key,
                           "reason": line[:300]})
        out.append((False, f"retry {tries}/{RETRY_CAP} of {key} did not file, "
                           f"still queued: {line}"))
        if tries >= RETRY_CAP:
            stuck = (f"[alert-to-linear] a queued alert failed {tries} retries "
                     f"and was left in the Linear queue for /linear-drain: "
                     f"{item.get('title', '')}")
            with _stated_by({}):
                s_code, s_line = file_alert(stuck, now=now)
            out.append((s_code == EXIT_OK, f"escalated {key}: {s_line}"))
        break
    return out


def file_and_drain(message: str) -> tuple[int, list[tuple[bool, str]]]:
    """main()'s job after its guards: file this alert, then retry the queue.

    The retry runs only when this alert's own line names a ticket, because that
    is the one proof this run has that Linear is answering. EXIT_OK is not that
    proof: a noise alert and a sustained-rule deferral return it without any
    API call, and draining on them during an outage spent a real entry's whole
    retry budget (PR #546 review round 2, finding 1). Each line carries whether
    it is a success, so a failed retry reaches stderr even when this alert filed.
    """
    code, line = file_alert(message)
    lines = [(code == EXIT_OK, line)]
    if code == EXIT_OK and _FILED_LINE.match(line):
        lines.extend(drain_queued_alerts())
        # The floor list's producer rides the same good run as the drain, once a
        # day. DETACHED, never inline: the 30-day read took 17.5s live
        # (2026-12-20), and slack-notify.sh caps this whole call at `timeout 20`,
        # so an inline read would turn one good filing a day into a reported
        # failure.
        said = _spawn_precision_refresh(time.time())
        if said:
            lines.append((True, said))
    return code, lines


def _spawn_precision_refresh(now: float) -> str | None:
    """Start `--precision-refresh` in the background when the list is stale.

    Production state dir only, and never under a test: a redirected state dir,
    a pytest run or a loopback Linear URL is a fixture, and a fixture must not
    start a live read that writes the real floor list.
    """
    if (_state_dir() != _default_state_dir() or os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("KIPI_LINEAR_API_URL")
            or os.environ.get("KIPI_NOTIFY_TEST_ISOLATED") == "1"):
        return None
    prior = _read_state(PRECISION_STATE_KEY)
    try:
        if now - float(prior.get("computed_at", 0)) < PRECISION_REFRESH_HOURS * 3600:
            return None
    except (TypeError, ValueError):
        pass
    try:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "--precision-refresh"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        return f"precision floor read not started ({exc})"
    return "precision floor read started in the background (daily)"


DIGEST_KEY = "alert-budget-digest"
DIGEST_TITLE = "Alert intake digest: alerts over the daily budget (ASK-3948)"


def _budget_day(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now))


@contextlib.contextmanager
def _budget_lock():
    """ONE lock for the day's tally, held only for a read-modify-write.

    The fingerprint lock does not cover this: two DIFFERENT shapes each hold
    their own lock and would both read "1 used" and both create. So the slot is
    reserved here BEFORE the create and refunded if the create fails, which is
    how "counted only after a successful create" holds without holding a lock
    across a 30s Linear call. Never raises; a lock that cannot be taken still
    yields, because a stuck tally must not stop an alert.
    """
    fh = None
    try:
        os.makedirs(_state_dir(), exist_ok=True)
        fh = open(os.path.join(_state_dir(), "budget.lock"), "a+")
        fcntl.flock(fh, fcntl.LOCK_EX)
    except OSError:
        pass
    try:
        yield
    finally:
        if fh is not None:
            with contextlib.suppress(OSError):
                fcntl.flock(fh, fcntl.LOCK_UN)
            fh.close()


def _budget_key(now: float) -> str:
    return f"budget-{_budget_day(now)}"


def _budget_reserve(message: str, now: float,
                    repeat: str = "") -> tuple[bool, str, tuple]:
    """(admit, reason, refund-token). Charges the slot when admitted. A
    persistent `repeat` is judged without the queue line, on the day budget."""
    detector, klass = alert_detector(message), budget_class(message)
    depth = None
    if klass == "budgeted" and not repeat:
        depth, note = read_queue_depth(now)
        if note:
            print(f"alert-to-linear: {note}", file=sys.stderr)
    with _budget_lock():
        key = _budget_key(now)
        tally = _read_state(key)
        admit, reason = budget_admits(tally, detector, klass, depth)
        if admit:
            _write_state(key, budget_charge(tally, detector, klass))
    return admit, reason, (key, detector, klass)


def intake_decision(message: str, now: float) -> str:
    """What the intake gates would do with this line, written nowhere. The same
    rules in the same order as _file_alert_serialized: precision floor, then
    budget_admits with the queue depth. Dedupe, noise and the sustained rule run
    before these and are not judged here; the line says so."""
    detector, klass = alert_detector(message), budget_class(message)
    head = f"class={klass} detector='{detector}'"
    # The refusals file_alert asks first (RULE-2026-12-13-CONSUMER and
    # NOUNBUILDABLE), so a dry run of a memory or disk line says what production does.
    why = no_consumer(message, fingerprint(message))
    if why:
        return f"{head}: refused, opens no ticket ({why})"
    if klass == "budgeted":
        low = precision_floored(detector, now)
        if low is not None:
            return f"{head}: would digest (below precision floor)"
    depth = None
    repeat = persistent_repeat(_read_state(fingerprint(message)), message, now)
    if klass == "budgeted" and not repeat:
        depth, note = read_queue_depth(now)
        if note:
            head += f" [{note}]"
    admit, reason = budget_admits(_read_state(_budget_key(now)), detector, klass, depth)
    if admit and repeat:
        reason = repeat
    verdict = "would file its own ticket" if admit else "would digest, opens no ticket"
    return (f"{head}: {verdict} ({reason}); digest "
            f"{_read_state(DIGEST_KEY).get('identifier') or 'not open yet'}; "
            "dedupe, noise and sustained rule not judged")


def _budget_refund(token: tuple) -> None:
    key, detector, klass = token
    with _budget_lock():
        _write_state(key, budget_charge(_read_state(key), detector, klass, -1))


def _digest(message: str, fp: str, ln, now: float, reason: str,
            key: str = DIGEST_KEY, title: str = DIGEST_TITLE,
            intro: str | None = None, heading: str = "Over budget") -> tuple[int, str]:
    """Put an over-budget alert on the ONE open digest ticket instead of its own.

    One digest for the fleet, not one per detector: a flood across 40 detectors
    would otherwise open 40 digests, which is the flood again. A shape already
    put on the digest today is counted, not commented, so one alert repeating
    all day is one line. Its own fingerprint state gets no ticket, so tomorrow
    it files normally if it is still firing.

    Called under the alert's fingerprint lock; takes the digest's lock inside
    it. The digest path never takes another alert's lock, so the order cannot
    invert.
    """
    day = _budget_day(now)
    own = _read_state(fp)
    if own.get("digested_day") == day:
        _write_state(fp, {**own, "digested_count": int(own.get("digested_count", 1)) + 1,
                          "last_at": now})
        return EXIT_OK, (f"digested into {own.get('digest_identifier') or '?'} "
                         f"(again today, counted): {title_for(message)}")
    line = f"- {reason}: `{title_for(message)}`"
    unresolved_labels: list = []
    with _fingerprint_lock(key) as held:
        if not held:
            return _create_failed(message, fp, "digest lock not taken")
        dstate = _read_state(key)
        open_id = None
        if dstate.get("issue_id"):
            try:
                issue = (ln.graphql(ISSUE_STATE_QUERY, {"id": dstate["issue_id"]})
                         or {}).get("issue") or {}
            except Exception:
                issue = {}
            if ticket_is_open(issue):
                open_id = issue["id"]
        try:
            if open_id:
                ln.graphql(COMMENT_CREATE, {"input": {
                    "issueId": open_id,
                    "body": f"{heading} {day}:\n{line}\n\n```\n{message}\n```"}})
                ident = dstate.get("identifier", "?")
            else:
                teams = (ln.graphql(TEAM_QUERY, {"key": TEAM_KEY}) or {}).get("teams") or {}
                nodes = teams.get("nodes") or []
                if not nodes:
                    return _create_failed(message, fp, f"no Linear team {TEAM_KEY!r}")
                payload = {
                    "title": title, "teamId": nodes[0]["id"],
                    "description": ((intro if intro is not None else
                        "Alerts that arrived after the day's intake budget was "
                        f"used ({BUDGET_GLOBAL_PER_DAY} a day fleet-wide, "
                        f"{BUDGET_PER_DETECTOR_PER_DAY} a day per detector). Each "
                        "one is a comment here instead of a ticket. Security, "
                        # No "disk floor" here (ASK-7043): disk-low alerts are
                        # never filed, and the words matched the disk-low route.
                        "data loss and red main alerts always file "
                        "and use a slot, so a day's count can pass the cap. "
                        "A detector "
                        "that keeps landing here is the thing to fix.\n\n") +
                        f"First, {day}:\n{line}\n\n```\n{message}\n```\n\n"
                        f"<!-- kipi-alert-fingerprint: {key} -->"),
                }
                payload["description"] = _exec_shape(payload["title"], payload["description"],
                                                     ALERT_CHECK_HINT)
                label_ids = _label_ids(ln, nodes[0]["id"], [OWNER_LABEL, TRIAGE_LABEL],
                                       unresolved_labels)
                if label_ids:
                    payload["labelIds"] = label_ids
                # ASK-839: a ticket with no project is unreachable by every
                # checkout. The digest is fleet-wide, so it goes to the project
                # of the checkout running this script, not the alerting repo.
                project_id = _project_id_for(ln, nodes[0]["id"],
                                             _digest_project_candidates())
                if project_id:
                    payload["projectId"] = project_id
                data = ln.graphql(ISSUE_CREATE, {"input": payload})
                issue = ((data or {}).get("issueCreate") or {}).get("issue") or {}
                if not issue.get("id"):
                    return _create_failed(message, fp, "digest issueCreate returned no issue")
                ident = issue.get("identifier")
                _write_state(key, {"issue_id": issue["id"], "identifier": ident,
                                          "first_at": now})
        except Exception as exc:
            return _create_failed(message, fp, f"digest write failed ({exc})")
    _write_state(fp, {**own, "digested_day": day, "digested_count": 1, "last_at": now,
                      "digest_identifier": ident})
    out = f"digested into {ident} ({reason}): {title_for(message)}"
    if unresolved_labels:
        out += f" [DEGRADED: no {', '.join(unresolved_labels)} label]"
    return EXIT_OK, out


def _digest_project_candidates() -> list:
    """project_candidates' caller-stated and own-checkout rungs only: the
    digest is not about the repo of whichever alert happened to open it."""
    names = [n for n in (os.environ.get("KIPI_ALERT_PROJECT", "").strip(),
                         os.environ.get("KIPI_ALERT_FALLBACK_PROJECT", "").strip())
             if n]
    with contextlib.suppress(Exception):
        own = _own_checkout_project(_registry_rows())
        if own and own not in names:
            names.append(own)
    return names


# THE DETECTOR PRECISION FLOOR (ASK-7789, C7 of fewer-tickets-process-2026-12-08.md).
#
# Why a floor and not one more cap: the budget above and ASK-7757's escalation
# handle VOLUME per day. Neither sees a detector that files one ticket a day for a
# month and is wrong almost every time; each of those still costs a triage read.
# alert-to-linear was the largest open-ticket producer in that analysis (11.8 a
# day), and the circling RCA (rca-chief-and-queue-circling-2026-12-21.md, root
# cause 3) found preflight alerts canceled in bulk and then filed again. Tricorder
# (Sadowski et al., CACM 2018) switches an analyzer off when its findings are
# mostly ignored; this is that rule, measured on our own closed tickets.
#
# Worked = closed Done with a merged GitHub PR attached. Everything else that
# closed (Canceled, Duplicate, Done with no merged PR) is unworked. Open tickets
# are not scored: an open ticket has no outcome yet.
# ONE place for the numbers. The floor is the ticket's 10% PRECISION, which is far
# more lenient than Tricorder's 10% false positives: a first cut that only
# catches detectors that are nearly always noise.
PRECISION_FLOOR = 0.10           # ASK-7789
PRECISION_MIN_SAMPLE = 10        # ASK-7789: below this many closed tickets, no verdict
PRECISION_WINDOW_DAYS = 30       # ASK-7789: a detector recovers on the next 30-day read
PRECISION_REFRESH_HOURS = 24
# A BULK SWEEP IS NOT A VERDICT (ASK-7789 r2). The circling RCA counted 3,785
# tickets canceled in bulk in 30 days, ASK-7038 (an alert that was right) among
# them. Measured 2026-12-20 on the 1,989 alert tickets canceled in 30 days:
# 1,897 were closed within 5 minutes of at least 9 other alert closes. A close
# without a merged PR inside such a burst is UNREAD and leaves the denominator;
# scored as noise, it would floor a detector for a queue nobody worked.
SWEEP_WINDOW_SECONDS = 300       # ASK-7789: +/- this many seconds around a close
SWEEP_MIN_BATCH = 10             # ASK-7789: closes in that window, this one included
# A floor list older than this is ignored and every detector files normally. A
# stale list must fail toward filing: a detector fixed last week would otherwise
# stay muted on a read nobody refreshed.
PRECISION_STALE_HOURS = 72
PRECISION_STATE_KEY = "precision-floor"
PRECISION_DIGEST_TITLE = "Low-precision detector digest: {detector} (ASK-7789)"
_PRECISION_DIGEST_PREFIX = PRECISION_DIGEST_TITLE.split("{", 1)[0]

PRECISION_QUERY = """
query($team: String!, $since: DateTimeOrDuration!, $after: String) {
  issues(first: 50, after: $after, filter: {
    team: { key: { eq: $team } },
    and: [
      { or: [ { description: { contains: "kipi-alert-fingerprint" } },
              { description: { contains: "kipi-alert-promoted" } } ] },
      { or: [ { completedAt: { gte: $since } }, { canceledAt: { gte: $since } } ] }
    ] }) {
    pageInfo { hasNextPage endCursor }
    nodes { identifier title state { name type } completedAt canceledAt
            attachments(first: 10) { nodes { url metadata } } }
  }
}
"""


def ticket_outcome(node: dict) -> str | None:
    """'worked', 'unworked', or None for a ticket that has not closed."""
    st = ((node.get("state") or {}).get("type") or "").lower()
    if st == "canceled":
        return "unworked"
    if st != "completed":
        return None
    for att in ((node.get("attachments") or {}).get("nodes") or []):
        meta = att.get("metadata") or {}
        if "/pull/" in (att.get("url") or "") and str(meta.get("status", "")).lower() == "merged":
            return "worked"
    return "unworked"


def _closed_at(node: dict) -> float | None:
    raw = node.get("canceledAt") or node.get("completedAt")
    try:
        return datetime.datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def swept(nodes: list) -> set:
    """Indexes of closes that were part of a bulk sweep: no merged PR, and at
    least SWEEP_MIN_BATCH closes without one within SWEEP_WINDOW_SECONDS of it.
    A worked ticket is never swept, so a burst of real fixes cannot erase itself."""
    times = sorted((t, i) for i, n in enumerate(nodes)
                   if ticket_outcome(n) == "unworked" and (t := _closed_at(n)) is not None)
    stamps = [t for t, _ in times]
    return {i for t, i in times
            if bisect.bisect_right(stamps, t + SWEEP_WINDOW_SECONDS)
            - bisect.bisect_left(stamps, t - SWEEP_WINDOW_SECONDS) >= SWEEP_MIN_BATCH}


def detector_precision(nodes: list) -> dict:
    """{detector: {worked, total, precision, klass}} over CLOSED alert tickets.

    Keyed by alert_detector() on the title, the same key the daily budget uses,
    so "this detector" means one thing in both rules. The digests themselves are
    skipped: they are this file's own output, not a detector's.
    """
    out: dict = {}
    # Digests are dropped BEFORE the sweep count: they are this file's output,
    # and nine real closes plus one digest are not a ten-ticket sweep (PR #1328 r1).
    nodes = [n for n in nodes
             if not (n.get("title") or "").startswith((DIGEST_TITLE, _PRECISION_DIGEST_PREFIX))]
    sweep = swept(nodes)
    for idx, node in enumerate(nodes):
        title = node.get("title") or ""
        outcome = ticket_outcome(node)
        if outcome is None:
            continue
        row = out.setdefault(alert_detector(title), {"worked": 0, "total": 0, "unread": 0,
                                                     "klass": budget_class(title)})
        if idx in sweep:
            row["unread"] += 1
            continue
        row["total"] += 1
        row["worked"] += outcome == "worked"
    for row in out.values():
        row["precision"] = row["worked"] / row["total"] if row["total"] else 0.0
    return out


def below_floor(report: dict) -> list:
    """The detectors that stop filing single tickets. Pure: the rule in one place.

    Spillover is not alert intake and has its own limit (ASK-3949), and an exempt
    class (security, data loss, red main) always files, so neither is floored.
    "unknown" is alert_detector's fallback for a line it cannot parse: unrelated
    alerts pooled under one name, not a detector (0.05 on the live read
    2026-12-20), so muting it would mute alerts nobody measured.
    """
    return sorted(d for d, r in report.items()
                  if r["klass"] == "budgeted" and d != "unknown"
                  and r["total"] >= PRECISION_MIN_SAMPLE
                  and r["precision"] < PRECISION_FLOOR)


def fetch_closed_alert_tickets(ln, days: int = PRECISION_WINDOW_DAYS) -> list:
    nodes: list = []
    after = None
    while True:
        page = ((ln.graphql(PRECISION_QUERY, {"team": TEAM_KEY, "since": f"-P{days}D",
                                              "after": after}) or {}).get("issues") or {})
        nodes.extend(page.get("nodes") or [])
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage") or not info.get("endCursor"):
            return nodes
        after = info["endCursor"]


def precision_snapshot(ln, now: float) -> dict:
    report = detector_precision(fetch_closed_alert_tickets(ln))
    return {"computed_at": now, "window_days": PRECISION_WINDOW_DAYS,
            "floor": PRECISION_FLOOR, "min_sample": PRECISION_MIN_SAMPLE,
            "detectors": report, "floored": below_floor(report)}


def refresh_precision_floor(ln, now: float, force: bool = False) -> str | None:
    """Rewrite the floor list once a day. The ONE writer of PRECISION_STATE_KEY.

    Never takes a wait: a second caller that finds the lock held skips, because
    the first one is already writing the same day's read.
    """
    prior = _read_state(PRECISION_STATE_KEY)
    if (not force and prior.get("computed_at")
            and now - float(prior["computed_at"]) < PRECISION_REFRESH_HOURS * 3600):
        return None
    with _fingerprint_lock(PRECISION_STATE_KEY, wait=0) as held:
        if not held:
            return None
        snap = precision_snapshot(ln, now)
        _write_state(PRECISION_STATE_KEY, snap)
    return (f"precision floor read: {len(snap['detectors'])} detector(s), "
            f"below {PRECISION_FLOOR:.0%}: {', '.join(snap['floored']) or 'none'}")


def precision_floored(detector: str, now: float) -> dict | None:
    """The detector's row when the CURRENT floor list holds it, else None."""
    snap = _read_state(PRECISION_STATE_KEY)
    try:
        fresh = now - float(snap.get("computed_at", 0)) < PRECISION_STALE_HOURS * 3600
    except (TypeError, ValueError):
        return None
    if not fresh or detector not in (snap.get("floored") or []):
        return None
    return (snap.get("detectors") or {}).get(detector) or {}


def _precision_digest(message: str, fp: str, ln, now: float, detector: str,
                      row: dict) -> tuple[int, str]:
    """A floored detector's line goes on ITS digest, one open ticket per detector.

    That digest is also the one line in Sana's queue naming the detector to fix or
    retire: it is created owner:sana with the read in its first paragraph.
    """
    worked, total = int(row.get("worked", 0)), int(row.get("total", 0))
    read = (f"{worked} of {total} closed tickets fixed by a merged PR in the last "
            f"{PRECISION_WINDOW_DAYS} days")
    intro = (f"Detector `{detector}` is under the precision floor: {read}, under "
             f"{PRECISION_FLOOR:.0%} with at least {PRECISION_MIN_SAMPLE} closed "
             "(ASK-7789). Its alerts land here as comments instead of one ticket "
             "each. Fix the detector so it stops firing on non-problems, or retire "
             "it. It files normally again once a 30-day read puts it back over the "
             "floor.\n\n")
    slug = hashlib.sha256(detector.encode("utf-8")).hexdigest()[:12]
    return _digest(message, fp, ln, now, f"below precision floor ({read})",
                   key=f"precision-digest-{slug}",
                   title=PRECISION_DIGEST_TITLE.format(detector=detector)[:200],
                   intro=intro, heading="Below precision floor")


def print_precision_report(snap: dict) -> None:
    rows = sorted(snap["detectors"].items(),
                  key=lambda kv: (kv[1]["precision"], -kv[1]["total"]))
    print(f"precision floor (ASK-7789): window {snap['window_days']}d, floor "
          f"{snap['floor']:.0%}, min sample {snap['min_sample']}, "
          f"{sum(r['total'] for _, r in rows)} closed alert ticket(s) scored, "
          f"{sum(r.get('unread', 0) for _, r in rows)} swept unread (burst of "
          f"{SWEEP_MIN_BATCH} in +/-{SWEEP_WINDOW_SECONDS // 60}m), "
          f"{len(rows)} detector(s)")
    for det, r in rows:
        mark = "DIGEST" if det in snap["floored"] else (
            "too few" if r["total"] < snap["min_sample"] else (
                "not floored" if r["klass"] != "budgeted" else "ok"))
        print(f"  {r['worked']:>3}/{r['total']:<3} {r['precision']:>5.0%}  "
              f"unread {r.get('unread', 0):<4} "
              f"{r['klass']:<9} {mark:<11} {det}")
    print(f"would move to digest: {', '.join(snap['floored']) or 'none'}")


def file_alert(message: str, now: float | None = None) -> tuple[int, str]:
    """(exit_code, human line). The whole job, in one place.

    The decide-and-create half runs under this fingerprint's lock -- see
    _fingerprint_lock for why two concurrent callers otherwise open two
    permanent tickets for one condition. The noise check and the key lookup stay
    OUTSIDE it on purpose: neither can create anything, and every caller on the
    machine queueing behind a lock to be told "no key configured" would be a
    stall this path invented for itself.
    """
    now = time.time() if now is None else now
    if is_noise(message):
        _log_noise(message, now)
        return EXIT_OK, f"suppressed (noise, logged not filed): {title_for(message)}"
    fp = fingerprint(message)
    why = no_consumer(message, fp)
    if why:
        # Logged, never dropped: noise.log is this path's own local record of
        # every alert it chose not to file. EXIT_OK like noise, so a caller's
        # halt branch does not turn a ruled-out ticket into a failure page.
        # Two refusals share this exit: the row has no consumer (disk-low), or
        # the message is a report with nothing to fix (ASK-2551: "Everything on
        # track", "ok (was warn)"). The tag keeps them countable apart.
        # A third: nothing in the line for a builder to change (NOUNBUILDABLE).
        tag = ("not-a-failure" if why.startswith("not a failure")
               else "no-builder" if why.startswith("no builder target") else "no-consumer")
        _log_noise(f"[{tag}] {message} :: {why}", now)
        # spillover-linear-check.py reads "refused (no consumer" / "refused (not
        # a failure" as terminal, so the words stay fixed. Spillover is never
        # judged for a builder target, so it never sees the third wording.
        if tag == "no-builder":
            return EXIT_OK, (f"refused (no builder target, RULE-2026-12-21-NOUNBUILDABLE), "
                             f"logged to {_noise_log_path()}: {title_for(message)}")
        said = "not a failure" if tag == "not-a-failure" else "no consumer"
        return EXIT_OK, (f"refused ({said}, RULE-2026-12-13-CONSUMER), logged to "
                         f"{_noise_log_path()}: {title_for(message)}")
    ln = _load_linear()

    try:
        ln.linear_api_key()
    except Exception as exc:
        return EXIT_NO_KEY, f"no Linear key configured ({exc}); NOT filed: {message}"

    with _fingerprint_lock(fp) as held:
        return _file_alert_serialized(message, fp, ln, now, may_create=held)


def _file_alert_serialized(message: str, fp: str, ln, now: float,
                           may_create: bool = True) -> tuple[int, str]:
    """Read state -> decide -> create -> write state. Under the fingerprint lock.

    Split out rather than indented in place so the lock's extent is the function
    boundary. An `if`-shaped critical section is the kind that grows a new early
    `return` above the write and silently stops being covered.

    may_create IS THE STRUCTURAL HALF OF THE DEDUPE (PR #198 review round 5).
    The first cut of this fix proceeded normally when the lock could not be
    taken, on the reasoning that a swallowed alert is worse than a duplicate one.
    That reasoning is still true and the conclusion was still wrong: it made the
    duplicate depend on LOCK_WAIT_SECONDS being generous enough, and it was not.
    Creation is now gated on actually holding the lock, so no value of that
    number can bring the duplicate back.

    The counting path stays open without the lock, because it creates nothing.
    Two callers both counting overstates a repeat counter; that is a wrong
    number, and a wrong number is not a permanent object a human has to close.
    """
    prior = _read_state(fp)

    # No ticket in our state, but a drain may have made one: /linear-drain files
    # a queued alert without writing this cache. Adopt its identifier and let
    # the open-check below decide, so an open one counts a repeat and a closed
    # one is still a fresh recurrence. Linear's issue(id:) takes an identifier.
    if not prior.get("issue_id"):
        adopted = _drained_identifier(fp)
        if adopted:
            prior = {**prior, "issue_id": adopted, "identifier": adopted}
    prior = _successor_of(prior, fp)

    # A ticket already exists for this shape. Is it still open?
    if prior.get("issue_id"):
        try:
            issue = (ln.graphql(ISSUE_STATE_QUERY,
                                {"id": prior["issue_id"]}) or {}).get("issue") or {}
        except Exception:
            issue = {}
        keyed = bool(_KEYED.search(message))
        # RED AGAIN AFTER --recovered CLOSED IT: the same ticket comes back. An
        # order-dependent nightly goes red, green, red with no fix between, and
        # each red night opened one more permanent ticket (PR #1470 second seat).
        # A ticket a builder closed carries no closed_by, so a red after a claimed
        # fix is still a fresh ticket.
        reopen = bool(keyed and issue.get("id") and not ticket_is_open(issue)
                      and prior.get("closed_by") == "recovered")
        still_open = ticket_is_open(issue) or reopen
        if still_open:
            # Keep the UUID Linear just returned. An adopted ticket arrives here
            # carrying its identifier (ASK-n); commentCreate and the state file
            # have only ever been given the UUID, so that is what goes on.
            prior = {**prior, "issue_id": issue["id"]}
            count = int(prior.get("count", 1)) + 1
            last_comment = float(prior.get("last_comment_at", prior.get("first_at", 0)))
            said = False
            # A keyed shape whose content changed (a new failing set) is news
            # now, not after the quiet window, and its ticket is rewritten.
            new_content = keyed and (reopen or prior.get("last_message") != message)
            # Rewritten first: a comment about a set the body does not carry would
            # repeat on every retry (PR #1470 review r1).
            rewritten = new_content and _replace_keyed_content(ln, prior["issue_id"], message, reopen)
            if new_content and not rewritten:
                return EXIT_FAILED, (f"the new content did not reach {prior.get('identifier', '?')}; "
                                     f"the ticket is unchanged. NOT filed: {message}")
            if new_content or (now - last_comment) >= REPEAT_COMMENT_AFTER_HOURS * 3600:
                try:
                    ln.graphql(COMMENT_CREATE, {"input": {
                        "issueId": prior["issue_id"],
                        "body": (f"Still firing. {count} occurrence(s) since this "
                                 f"ticket opened.\n\nMost recent:\n```\n{message}\n```"),
                    }})
                    said = True
                except Exception:
                    pass
            for spent in ("closed_at", "closed_by"):
                prior.pop(spent, None)
            state = {**prior, "count": count, "last_at": now,
                     "last_comment_at": now if said else last_comment}
            if keyed:
                state["last_message"] = message
            _write_state(fp, state)
            tail = (" (reopened)" if reopen else " (description replaced)") if rewritten else ""
            return EXIT_OK, (f"repeat #{count} on {prior.get('identifier', '?')}"
                             f"{' (commented)' if said else ' (counted)'}{tail}")
        # Closed or gone: Sana dealt with it and it came back. That is a NEW
        # ticket on purpose -- reopening a closed one hides the recurrence,
        # which is the signal worth having.

    # THE ONE DOOR TO A PERMANENT LINEAR OBJECT, and it is barred to anyone not
    # holding this fingerprint's lock. Everything above this line either counts
    # an existing ticket or returns; everything below creates one. Placed here
    # rather than at the top of the function on purpose: the counting path is
    # safe unlocked and refusing it would drop occurrences for no gain.
    #
    # NOT SILENT. EXIT_FAILED with the message intact is slack-notify.sh's
    # documented "attempted and FAILED", which its callers already handle -- the
    # heartbeat's halt branch turns exactly this into a non-zero exit, so the
    # condition still reaches Linear through the launchd detector. A repeat that
    # is reported as unfiled costs one generic ticket that dedupes; a duplicate
    # create costs a permanent one that does not.
    if not may_create:
        return EXIT_FAILED, (
            f"another writer holds this alert's lock and did not publish a "
            f"ticket within {LOCK_WAIT_SECONDS:g}s; refusing to create a "
            f"duplicate. NOT filed: {message}")

    # THE SUSTAINED-FAILURE GATE, for the one fingerprint named at the top.
    #
    # Placed AFTER the may_create guard on purpose: only a lock holder advances
    # the counter, so two concurrent callers cannot each bank an observation and
    # jointly reach the threshold on what was one firing. The unlocked caller
    # returns exactly what it returned before this rule existed.
    #
    # The state written here keeps `pending_count`; the create path below
    # REPLACES the whole state dict, so a filed ticket clears the counter and the
    # next recurrence after a close has to earn its ticket the same way. Without
    # that, one deferral would buy silence forever and every later firing would
    # file on sight.
    pending = int(prior.get("pending_count", 0)) + 1
    if sustained_defers(fp, pending):
        _write_state(fp, {**prior, "pending_count": pending, "last_at": now,
                          "pending_first_at": prior.get("pending_first_at", now)})
        return EXIT_OK, (
            f"deferred (sustained rule: observation {pending} of "
            f"{SUSTAINED_MIN_OBSERVATIONS} for this shape); NOT filed: "
            f"{title_for(message)}")

    # THE INTAKE BUDGET (ASK-3948). Here, after the may_create guard and the
    # sustained gate, so only a lock holder that would really create spends a
    # slot, and a repeat on an open ticket (handled above) never touches it.
    # THE PRECISION FLOOR (ASK-7789). Before the budget, so a floored detector
    # spends no slot. Budgeted class only: an exempt alert always files.
    if budget_class(message) == "budgeted":
        detector = alert_detector(message)
        low = precision_floored(detector, now)
        if low is not None:
            return _precision_digest(message, fp, ln, now, detector, low)
    admit, reason, token = _budget_reserve(message, now, persistent_repeat(prior, message, now))
    if not admit:
        return _digest(message, fp, ln, now, reason)
    created = False
    try:
        code, line = _create_own_ticket(message, fp, ln, now)
        created = line.startswith("filed ")
        return code, line
    finally:
        # A slot is spent only by a ticket that exists. A failed or raising
        # create gives it back, so a Linear outage cannot use up the day.
        if not created:
            _budget_refund(token)


def _create_own_ticket(message: str, fp: str, ln, now: float) -> tuple[int, str]:
    """The create half of _file_alert_serialized, split out so the budget's
    refund wraps every exit of it. Same lock; called only from there."""
    # Bound BEFORE the try, never inside it. A name first assigned inside a
    # try/except is only bound on the paths that got that far, and the read of
    # it below sits outside the block -- the shape that turns one failure into a
    # NameError wearing the wrong failure's name.
    unresolved_labels: list = []

    try:
        teams = (ln.graphql(TEAM_QUERY, {"key": TEAM_KEY}) or {}).get("teams") or {}
        nodes = teams.get("nodes") or []
        if not nodes:
            return _create_failed(message, fp, f"no Linear team {TEAM_KEY!r}")
        team_id = nodes[0]["id"]

        payload = {
            "title": title_for(message),
            "teamId": team_id,
            "description": _alert_description(message, fp),
        }
        payload["description"] = _exec_shape(payload["title"], payload["description"],
                                             ALERT_CHECK_HINT)
        # BOTH labels, and `needs-triage` only on a ticket being CREATED. A
        # repeat lands in the branch above and never reaches here, so re-marking
        # an issue a human already routed is structurally impossible rather than
        # merely avoided -- if this ran on the repeat path it would undo triage
        # every time the condition fired again.
        wanted = [OWNER_LABEL] if _KEYED.search(message) else [OWNER_LABEL, TRIAGE_LABEL]
        label_ids = _label_ids(ln, team_id, wanted,
                               unresolved_labels)
        if label_ids:
            payload["labelIds"] = label_ids

        # A PROJECT IS ROUTING, NOT DECORATION (ASK-839). This payload carried
        # teamId + labelIds and nothing else, so every alert landed project-unset.
        # An unset project cannot route to any checkout: linear-worker.sh's
        # in_this_repo() is false for it in every repo at once, so no rotation, no
        # cursor and no clone reaches it. Measured on the live board 2026-08-15:
        # 81 open alert tickets, all unset, and the DoR drafter had already
        # promoted 19 of them into ready-shaped work that was therefore
        # permanently UNREACHABLE -- 43% of that whole bucket. The `[repo]` prefix
        # this file already writes into the TITLE was that same fact, sitting in a
        # field no query can filter on.
        project_id = _project_id_for(ln, team_id, project_candidates(message))
        stated = (os.environ.get("KIPI_ALERT_PROJECT") or "").strip()
        # Only when it fell back: the repo path or label may still name the right one.
        if (stated and not _project_id_for(ln, team_id, [stated])
                and project_id == _project_id_for(ln, team_id, _digest_project_candidates())):
            payload["description"] = (
                f"The Linear project {stated!r} did not resolve, so this is filed where alerts "
                "without a project go.\n\n" + payload["description"])
        if project_id:
            payload["projectId"] = project_id

        data = ln.graphql(ISSUE_CREATE, {"input": payload})
        issue = ((data or {}).get("issueCreate") or {}).get("issue") or {}
        if not issue.get("id"):
            return _create_failed(message, fp, "issueCreate returned no issue")
    except Exception as exc:
        return _create_failed(message, fp, f"Linear create failed ({exc})")

    _write_state(fp, {"issue_id": issue["id"],
                      "identifier": issue.get("identifier"),
                      "count": 1, "first_at": now, "last_at": now,
                      "last_comment_at": now,
                      **({"last_message": message} if _KEYED.search(message) else {})})
    line = f"filed {issue.get('identifier')} {issue.get('url', '')}".strip()
    if unresolved_labels:
        # STILL EXIT_OK: the alert landed, which is the job. The suffix is so the
        # run's own summary line cannot read as an unqualified success while the
        # label the triage measurement depends on is absent.
        line += f" [DEGRADED: no {', '.join(unresolved_labels)} label]"
    return EXIT_OK, line


def _is_test_file(word: str) -> bool:
    base = word.rsplit("/", 1)[-1]
    return (base in ("pytest", "py.test")
            or any(base.startswith(p) and base.endswith(x)
                   for p in ("test-", "test_") for x in (".sh", ".py", ".bash")))


def _is_test_cmd(cmd: str) -> bool:
    """slack-notify.sh `_kipi_test_cmd`, ported: the program, or the first
    non-option word after an interpreter, is a test file; `-m pytest|unittest`
    counts; a `-c` payload is free text and never does."""
    w = cmd.split()
    if not w:
        return False
    prog = w[0].rsplit("/", 1)[-1]
    interp = (prog in ("bash", "sh", "zsh", "dash", "-bash", "-zsh", "-sh")
              or prog.startswith(("python", "Python")))
    if not interp:
        return _is_test_file(w[0])
    i = 1
    while i < len(w):
        tok = w[i]
        if tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]:
            return False
        if tok == "-m":
            return i + 1 < len(w) and w[i + 1] in ("pytest", "unittest")
        if tok.startswith("-"):
            i += 1
            continue
        return _is_test_file(tok)
    return False


def _proc_by_ps(pid):
    """Read (ppid, command) with ps, or return None if ps cannot do so."""
    try:
        result = subprocess.run(["ps", "-o", "ppid=", "-o", "command=", "-p", str(pid)],
                                capture_output=True, text=True, timeout=5)
        out = result.stdout.strip()
        if result.returncode or not out:
            return None
        ppid, _, command = out.partition(" ")
        return int(ppid), command.strip()
    except Exception:
        return None


def _test_above():
    """("test", (pid, command)), ("no", None) or ("unknown", None) for the programs above us.
    An unreadable step starts the walk again, twice: ps can fail once under load, and a
    parent that ends in the middle gives its child a new one (PR 1787 review)."""
    for wait in (0, 0.5, 2):
        time.sleep(wait)
        pid = os.getppid()
        for _ in range(40):
            if pid <= 1:
                return "no", None
            proc = _proc_by_ps(pid)
            if proc is None:
                break
            if _is_test_cmd(proc[1]):
                return "test", (pid, proc[1])
            pid = proc[0]
    return "unknown", None


def _ancestor_runs_a_test():
    """(pid, command) of the first ancestor running a test, else None.
    An unreadable chain is unknown, not no test: the alert is still filed because
    swallowing a real alert is worse than the fixture leak this guard closes."""
    return _test_above()[1]


# --- RECOVERY (ASK-2551) -------------------------------------------------------
#
# THE SCAR. alert-to-linear filed 2,130 tickets since October and closed none:
# 646 were cancelled by hand on 2026-12-06, and ASK-7101 (a 06:10 podcast send
# failure) stayed open after the 06:23 retry delivered. Inflow was automated and
# outflow was a person, so the board only grew. PR #1204 closed the one shape the
# launchd detector owns; every other emitter still had no way to say "that
# condition is gone".
#
# THE EMITTER SAYS IT, NOT THIS FILE. Only the code that raised an alert knows it
# recovered, so it re-sends the SAME message with --recovered. Same message means
# same fingerprint (volatile spans are stripped), so no key registry exists to
# drift: the failure and its recovery are tied by construction.
#
# NEVER CREATES. A recovery with no open ticket is a no-op, because a "recovered"
# ticket would be the exact inflow this closes. It also does not take the
# creation budget or the sustained-failure gate: neither can apply to a close.
# "started" is closable on purpose (the condition is gone whatever the state);
# the allowlist is of OPEN types, so Linear's `duplicate` type is never touched.
RECOVER_OPEN_TYPES = ("triage", "backlog", "unstarted", "started")
RECOVER_COMMENT = ("Recovered. The emitter reported this alert's condition has "
                   "cleared.\n\nEvidence: {evidence}\n\nThe alert that opened this "
                   "ticket:\n```\n{message}\n```\nClosed by alert-to-linear "
                   "--recovered (ASK-2551). If it fires again, {again}.")


def _done_state_id(ln, team_id: str) -> str:
    """The team's first `completed` state (Done), or "" when it has none."""
    nodes = (((ln.graphql(ln.TEAM_STATES_QUERY, {"teamId": team_id}).get("team")
               or {}).get("states") or {}).get("nodes") or [])
    done = sorted((n for n in nodes if n.get("type") == "completed"),
                  key=lambda n: n.get("position") or 0)
    return done[0]["id"] if done else ""


def _retire_state_id(ln, team_id: str) -> str:
    """The workflow state a superseded ticket closes into, or "".

    Canceled, not Done: the aggregate is being replaced, not completed. A team
    may carry both Canceled and Duplicate; either retires it, with the plain
    Canceled state preferred.
    """
    nodes = (((ln.graphql(ln.TEAM_STATES_QUERY, {"teamId": team_id}).get("team")
               or {}).get("states") or {}).get("nodes") or [])
    closed = [n for n in nodes if n.get("type") in ("canceled", "duplicate")]
    if not closed:
        return _done_state_id(ln, team_id)
    rank = {"canceled": 0, "duplicate": 1}
    closed.sort(key=lambda n: (rank.get((n.get("name") or "").lower(), 2),
                               n.get("position") or 0))
    return closed[0]["id"]


def _legacy_watchdog_fingerprints(message: str) -> list:
    """The two fingerprints the pre-ASK-7895 aggregate shape can own.

    The old rollup normalizer collapsed the job list, and `_VOLATILE` collapsed
    the count, so one synthetic aggregate per condition reproduces the exact
    fingerprint without knowing which jobs the open ticket names. The NOT-filed
    suffix was its own condition then, so it is a second fingerprint.
    """
    job = _WATCHDOG_JOB_HEAD.match((message or "").strip())
    if not job:
        return []
    base = (f"{job.group(1)}launchd watchdog: 1 job issue(s) -- "
            "com.example.job (exit 1)")
    return list(dict.fromkeys(
        [fingerprint(base), fingerprint(base + " [NOT filed to Linear: 1]")]))


LEGACY_RETIRE_COMMENT = (
    "Retired by ASK-7895: the launchd watchdog now files one alert and one "
    "health ticket per job, so this aggregate duplicated {replacement}. "
    "The per-job tickets are the unit of work now; this ticket is closed so "
    "the same failures are not tracked twice.")


def _retire_legacy_watchdog(ln, message: str, replacement: str, now: float) -> list:
    """Close an open pre-ASK-7895 aggregate ticket, once, after a per-job
    ticket exists. Returns the identifiers retired.

    Called only by `retire_legacy_watchdog_batch`, after every affected per-job
    alert in that watchdog run has landed. Closing the aggregate first would
    leave a window where the old ticket is gone and a replacement write failed.
    The `retired_at` marker makes the migration idempotent; a failed write
    leaves it unset and the next complete batch tries again.
    """
    retired = []
    for legacy_fp in _legacy_watchdog_fingerprints(message):
        prior = _read_state(legacy_fp)
        if not prior.get("issue_id") or prior.get("retired_at"):
            continue
        with _fingerprint_lock(legacy_fp) as held:
            prior = _read_state(legacy_fp)
            if not held or not prior.get("issue_id") or prior.get("retired_at"):
                continue
            try:
                issue = (ln.graphql(ISSUE_RETIRE_QUERY,
                                    {"id": prior["issue_id"]}) or {}).get("issue") or {}
                if not ticket_is_open(issue):
                    _write_state(legacy_fp, {**prior, "retired_at": now})
                    continue
                team_id = ((issue.get("team") or {}).get("id")) or ""
                if not team_id:
                    nodes = ((ln.graphql(TEAM_QUERY, {"key": TEAM_KEY}) or {})
                             .get("teams") or {}).get("nodes") or []
                    team_id = nodes[0]["id"] if nodes else ""
                state_id = _retire_state_id(ln, team_id) if team_id else ""
                if not state_id:
                    continue
                identifier = (issue.get("identifier")
                              or prior.get("identifier") or legacy_fp)
                ln.graphql(COMMENT_CREATE, {"input": {
                    "issueId": issue["id"],
                    "body": LEGACY_RETIRE_COMMENT.format(
                        replacement=replacement or "its per-job tickets"),
                }})
                data = ln.graphql(ln.ISSUE_UPDATE, {
                    "id": issue["id"], "input": {"stateId": state_id}})
                if not (data or {}).get("issueUpdate", {}).get("success"):
                    continue
                _write_state(legacy_fp, {**prior, "retired_at": now,
                                         "retired_by": replacement or ""})
                retired.append(identifier)
                print(f"alert-to-linear: retired legacy aggregate {identifier} "
                      f"-> {replacement}")
            except Exception as exc:  # noqa: BLE001 - migration must not break the alert
                print(f"alert-to-linear: legacy aggregate retirement skipped "
                      f"for {legacy_fp}: {exc}", file=sys.stderr)
    return retired


def retire_legacy_watchdog_batch(alerts, ln=None, now: float | None = None) -> list:
    """Retire the pre-ASK-7895 aggregate after a WHOLE watchdog run lands.

    `alerts` is (message, landed) for each alert the run attempted. Only the
    per-job watchdog messages vote; an unrelated alert in the same run does not
    hold the migration open. One failed per-job create leaves the old aggregate
    in place, because it is still the only ticket carrying that job.

    This is deliberately NOT called by file_alert(). Each per-job alert is an
    independent process, so only the caller that saw the whole batch can know
    whether every replacement exists.
    """
    rows = [(m, bool(landed)) for m, landed in alerts
            if _WATCHDOG_JOB_HEAD.match((m or "").strip())]
    if not rows or not all(landed for _message, landed in rows):
        return []
    now = time.time() if now is None else now
    ln = ln or _load_linear()
    retired = []
    seen = set()
    for message, _landed in rows:
        job = _WATCHDOG_JOB_HEAD.match(message.strip())
        prefix = (job.group(1).lower() if job else "")
        if prefix in seen:
            continue
        seen.add(prefix)
        retired.extend(
            _retire_legacy_watchdog(ln, message, "its per-job tickets", now))
    return retired


def _drop_queued_failure(fp: str) -> int:
    """Mark this shape's pending offline-queue entries drained, so a failure that
    never reached Linear cannot file a ticket AFTER its recovery was reported.
    The identifier is "recovered", which _IDENTIFIER does not match, so
    _drained_identifier never adopts it as a ticket."""
    queue = _load_queue()
    if queue is None:
        return 0
    n = 0
    try:
        for item in queue.pending_items():
            if (item.get("source") == ALERT_QUEUE_SOURCE
                    and item.get("fingerprint") == fp):
                _append_op(queue, {"op": "drain", "key": item["key"],
                                   "identifier": "recovered"})
                n += 1
    except Exception:
        return n
    return n


def recover_alert(message: str, evidence: str = "",
                  now: float | None = None) -> tuple[int, str]:
    """(exit_code, line). Close the open ticket for this alert's fingerprint.

    Under the fingerprint lock, same as a filing, so a recovery cannot interleave
    with the create it is closing. EXIT_OK for "nothing open" is deliberate: an
    emitter reports recovery on every clean run, and most have no ticket.
    """
    now = time.time() if now is None else now
    fp = fingerprint(message)
    evidence = (evidence or "").strip() or "the emitter reported recovery, no detail given"
    ln = _load_linear()
    try:
        ln.linear_api_key()
    except Exception as exc:
        return EXIT_NO_KEY, f"no Linear key configured ({exc}); recovery NOT applied: {message}"
    with _fingerprint_lock(fp):
        dropped = _drop_queued_failure(fp)
        prior = _read_state(fp)
        if not prior.get("issue_id"):
            adopted = _drained_identifier(fp)
            if adopted:
                prior = {**prior, "issue_id": adopted, "identifier": adopted}
        extra = f" (dropped {dropped} queued retry)" if dropped else ""
        if not prior.get("issue_id"):
            return EXIT_OK, f"recovered: no open ticket for this alert, nothing filed{extra}"
        try:
            issue = (ln.graphql(ISSUE_STATE_QUERY,
                                {"id": prior["issue_id"]}) or {}).get("issue") or {}
            state_type = ((issue.get("state") or {}).get("type") or "").lower()
            if not issue.get("id") or state_type not in RECOVER_OPEN_TYPES:
                return EXIT_OK, f"recovered: ticket already closed, nothing to do{extra}"
            team_id = ((issue.get("team") or {}).get("id")) or ""
            if not team_id:
                nodes = ((ln.graphql(TEAM_QUERY, {"key": TEAM_KEY}) or {})
                         .get("teams") or {}).get("nodes") or []
                team_id = nodes[0]["id"] if nodes else ""
            state_id = _done_state_id(ln, team_id) if team_id else ""
            if not state_id:
                return EXIT_FAILED, (f"recovery NOT applied: no completed state on team "
                                     f"{TEAM_KEY}; ticket left open: {message}")
            ln.graphql(COMMENT_CREATE, {"input": {
                "issueId": prior["issue_id"],
                "body": RECOVER_COMMENT.format(
                    evidence=evidence, message=message,
                    again="this ticket reopens" if _KEYED.search(message)
                    else "a new ticket opens")}})
            data = ln.graphql(ln.ISSUE_UPDATE, {"id": prior["issue_id"],
                                                "input": {"stateId": state_id}})
            if not (data or {}).get("issueUpdate", {}).get("success"):
                return EXIT_FAILED, (f"recovery NOT applied: issueUpdate refused for "
                                     f"{prior.get('identifier', '?')}")
        except Exception as exc:
            return EXIT_FAILED, (f"recovery NOT applied ({exc}); ticket left open: "
                                 f"{message}")
        _write_state(fp, {**prior, "closed_at": now, "closed_by": "recovered"})
        return EXIT_OK, f"closed {prior.get('identifier', '?')} on recovery{extra}"


def main(argv: list[str]) -> int:
    args = list(argv[1:])
    # ASK-7789: the per-detector precision read. --precision-report is read-only
    # (prints, writes nothing); --precision-refresh also rewrites the floor list.
    # Both read Linear and never write to it, but a test still gets no live read.
    if args and args[0] in ("--precision-report", "--precision-refresh"):
        if os.environ.get("PYTEST_CURRENT_TEST"):
            print("alert-to-linear: REFUSED under pytest (live Linear read)", file=sys.stderr)
            return EXIT_REFUSED_FIXTURE
        try:
            ln, now = _load_linear(), time.time()
            if args[0] == "--precision-refresh":
                print(refresh_precision_floor(ln, now, force=True)
                      or "precision floor: another writer holds the lock; not refreshed")
                snap = _read_state(PRECISION_STATE_KEY)
            else:
                snap = precision_snapshot(ln, now)
            print_precision_report(snap)
        except Exception as exc:
            print(f"alert-to-linear: precision read failed ({exc!r})", file=sys.stderr)
            return EXIT_FAILED
        return EXIT_OK
    # ASK-7789 intake lane: the intake decision for one line, read-only. No Linear
    # call, no state write, no slot charged: the live proof that an over-line
    # budgeted alert lands in the digest has to be runnable without filing one.
    if args and args[0] == "--dry-run":
        message = " ".join(args[1:]).strip()
        if not message:
            print("usage: alert-to-linear.py --dry-run <message>", file=sys.stderr)
            return EXIT_FAILED
        print(f"alert-to-linear: DRY RUN: {intake_decision(message, time.time())}")
        return EXIT_OK
    recovered = False
    evidence = ""
    if args and args[0] == "--recovered":
        recovered = True
        args = args[1:]
        if len(args) >= 2 and args[0] == "--evidence":
            evidence, args = args[1], args[2:]
    message = (args[0] if args else "").strip()
    if not message:
        return EXIT_OK

    # CAPTURE HATCH -- the isolation seam bash suites need, and the reason this
    # block exists at all.
    #
    # SCAR, 2026-08-10, ten minutes old when this was written. The bash guard
    # suite isolates itself by pointing KIPI_SLACK_WEBHOOK at a local capture
    # server, then asserts on what arrived. The moment the destination became
    # Linear that stub addressed nothing, so the suite's deliberate "a
    # production run still alerts" cases filed a REAL ticket (ASK-635, canceled).
    # Switching a chokepoint's destination silently invalidates every test stub
    # aimed at the old one, and the tests keep passing their own assertions right
    # up until they write to production.
    #
    # So the capture seam is part of the destination, not part of the caller: any
    # runner that can set an env var can redirect the write. Nothing is dropped
    # -- the message is appended to the file -- and it announces itself on
    # stderr, so this can never be mistaken for a delivered alert in a job log.
    capture = os.environ.get("KIPI_ALERT_CAPTURE")
    if capture:
        try:
            with open(capture, "a", encoding="utf-8") as fh:
                fh.write(("RECOVERED: " if recovered else "") + message + "\n")
        except OSError as exc:
            print(f"alert-to-linear: capture to {capture} failed ({exc}); "
                  f"NOT filed: {message}", file=sys.stderr)
            return EXIT_FAILED
        print(f"alert-to-linear: CAPTURED to {capture} (not filed to Linear): "
              f"{message}", file=sys.stderr)
        return EXIT_OK

    # FIXTURE GUARD (the same chokepoint fable-escalate.py uses for model calls).
    # SCAR 2026-08-01: three tests were found paging the founder's real Slack,
    # and while the fix sat unmerged an agent ran one from a worktree without it
    # and paged again. Per-test stubbing only protects tests someone remembered
    # to fix. A test written tomorrow must not be able to open a real ticket, so
    # the refusal lives here rather than in each suite.
    if os.environ.get("PYTEST_CURRENT_TEST"):
        print(f"alert-to-linear: REFUSED under pytest. NOT filed: {message}",
              file=sys.stderr)
        return EXIT_REFUSED_FIXTURE
    # ASK-6957 (sp-fc4ab068): a BASH suite that calls this file directly has no
    # PYTEST_CURRENT_TEST, and without KIPI_LINEAR_API_URL it filed for real.
    # slack-notify.sh closed that for its callers with an ancestor walk (ASK-743);
    # this is the same walk, so a direct call is held to the same bar. A suite
    # isolated by its own means (a loopback API URL, KIPI_NOTIFY_TEST_ISOLATED=1)
    # is let through, exactly as slack-notify lets it through.
    if (not os.environ.get("KIPI_LINEAR_API_URL")
            and os.environ.get("KIPI_NOTIFY_TEST_ISOLATED") != "1"):
        hit = _ancestor_runs_a_test()
        if hit:
            print(f"alert-to-linear: REFUSED -- fixture run (ancestor pid {hit[0]} "
                  f"runs a test: {hit[1][:160]}). NOT filed: {message}",
                  file=sys.stderr)
            return EXIT_REFUSED_FIXTURE

    if recovered:
        try:
            code, line = recover_alert(message, evidence)
        except Exception as exc:                   # never crash a Stop hook
            print(f"alert-to-linear: unexpected {exc!r}; recovery NOT applied: "
                  f"{message}", file=sys.stderr)
            return EXIT_FAILED
        print(f"alert-to-linear: {line}", file=sys.stdout if code == EXIT_OK else sys.stderr)
        return code

    try:
        code, lines = file_and_drain(message)
    except Exception as exc:                       # never crash a Stop hook
        print(f"alert-to-linear: unexpected {exc!r}; NOT filed: {message}",
              file=sys.stderr)
        return EXIT_FAILED

    # A failed alert stays readable in the job log. A silently swallowed alert is
    # the exact failure mode this whole path exists to prevent. Retry lines
    # follow this alert's own line; they never change this run's exit code.
    for ok, line in lines:
        print(f"alert-to-linear: {line}", file=sys.stdout if ok else sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
