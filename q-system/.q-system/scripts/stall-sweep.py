#!/usr/bin/env python3
"""stall-sweep.py -- every work item idle 24h names its next consumer, or turns red (ASK-4019).

Founder, 2026-11-08: "make sure that we still don't have tickets, PRs or any work
that goes to someone and stalls or stalls anywhere."

WHY A SWEEP AND NOT MORE CONSUMERS. The 2026-11-08 dead-end audit walked 56 exit
sites and found 22 with no consumer. Each fix closes one site; nothing noticed the
next one. This job does not move anything. It lists what has not moved in 24 hours
and asks one question of each item: which code moves it next? An item with no
answer is a gap, and a gap gets exactly one owner:sana ticket.

STUCK PRs (ASK-6798). A PR in a registry repo, or in any
repo under the fleet's GitHub owners, idle 24h with no live lane marker or worker
claim on its ticket, gets ONE Linear line through slack-notify.sh, naming the PR and
the fixer that selected it but did not run it. The line time is kept in
~/.local/state/kipi/stall-sweep/pr-lines.json; a push, review, check run or lane
clears it. RULE-2026-12-23-NOPRCOUNT: a PR never closes by age, and this sweep never
closes one at all. The line stands, and every hourly run names the PR's next step.
Excluded: a no-dispatch registry repo and the archived engagement.

THE POPULATION
  * tickets: team ASK, state Todo or In Progress (state types unstarted, started),
    updatedAt 24h or more ago. Chief is swept like every other project (ASK-7321):
    the 2026-11-08 skip (dead-end audit row C6) hid chief #597 idle
    21h on 2026-12-17, after Chief started carrying fleet tickets.
    A project no registry row names is a gap, not a skip (PR #654 round 3: the owner
    sweep leaves those tickets, so this is where they get a consumer). The archived
    engagement (RULE-2026-10-23-B) is skipped, tickets and repo: the founder's hook
    ps-archive-deny.sh is asked, the way pr-owner.py asks it, and a missing hook
    refuses the run. A gap ticket listing its work would steer an agent at the clean
    room.
  * PRs: open PRs in every fleet repo, assafkip/chief included (ASK-7321), with no
    commit, review or check run in 24h. Ownership with pr-owner.py is the split every
    repo already has: pr-owner moves a PR by age (review, merge, close); this sweep
    never closes one. It lines a PR nobody moved in 24h and names its next step.
  * worker attempts that started and never ended: a started ticket. The worker log
    has no machine-readable end record, so the end state that can be read is the
    ticket's (state, attempts-ledger row, tree claim, open PR), which is what
    linear-sync.py started_hold_reason already decides. It is asked, not copied.
    The attempts ledger is a set of counters with no start/end pair, so it cannot
    answer this on its own. An interactive lane holds no claim and writes no ledger
    row; its lane marker (ASK-4095) is read first, through linear-sync.py lane_marker.

WHERE IT RUNS. Pinned (job-checkouts.json), from its own tree at origin/main. Its
registry is that tree's instance-registry.json, the copy the pinned dispatcher reads
(kipi-dispatch.sh), so a project the dispatcher cannot see is reported as the gap it
is, never named as reachable. A row only the shared checkout carries is ASK-3967's.

THE CONSUMER, IN ready()'s ORDER (linear-worker.sh). A label ready() refuses maps
through hold-label-consumers.json (ASK-4011), the one table of hold labels. Every
other reason maps through REASONS below. Reachability is repo-preflight.sh, run once
per project, the same gate the worker runs (linear-worker.sh, ASK-840). That gate
fails closed, so a refusal is a gap only once it has held 24h (refusals.json); a
token blip is never a ticket. An alert goes to the alert lane first, as in ready(),
and is judged by linear-alert-triage.py promotion_refusal itself.

ONE TICKET PER GAP, NOT PER ITEM. On 2026-11-08, 44 idle tickets had no project. One
ticket each is 44 tickets for one missing router, and volume from one detector is a
signal about the detector. So a gap is a reason. A reason whose consumer is being
built (a registry `missing` row, or REASONS) already has its ticket: the sweep keeps
one marker comment there listing the items. A reason with no builder gets one filed
ticket (kipi-key stall-sweep/<reason>), never a duplicate. The comment is rewritten
only when the item set changes, so an hourly run is not an hourly write.

Exit codes:
  0  every idle item names a consumer, or its gap has an open ticket after this run
  1  red and unhanded: a gap with no open ticket (cap hit or write refused). A gap
     whose ticket was Canceled is declined, not red: a recorded decision, respected
     and listed (ASK-6332)
  2  usage
  3  no Linear key
  4  --apply refused under pytest
  9  incomplete: a read failed. A failed board walk, registry or archive hook
     writes nothing. Any other failed read is listed, and its items are skipped,
     never filed: "could not look" is not "nothing moves it"
  Every non-zero exit is read by launchd-health-check.py (com.kipi.launchd-health),
  which files a launchd-job-failing fleet alert from LastExitStatus.

Usage:
    python3 stall-sweep.py            # report only
    python3 stall-sweep.py --json     # the same, as JSON
    python3 stall-sweep.py --apply    # file gap tickets and gap comments
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

HERE = pathlib.Path(__file__).resolve().parent
QDIR = HERE.parent
sys.path.insert(0, str(HERE))

import linear_registry  # noqa: E402  (after sys.path, by design)

EXIT_OK = 0
EXIT_RED = 1
# gap_ticket's answer for a Canceled gap ticket; hand_gaps routes it to declined.
DECLINED_PREFIX = "declined:"
EXIT_USAGE = 2
EXIT_NO_KEY = 3
EXIT_REFUSED_FIXTURE = 4
EXIT_INCOMPLETE = 9

IDLE_HOURS = 24
OVERDUE_HOURS = 72
# Per run. A first run on a board that has never been swept must not mint a wall.
MAX_NEW_TICKETS = 3
MAX_COMMENT_WRITES = 12
# A comment lists this many items; the count above it is always the full number.
MAX_LISTED = 40

OWNER_LABEL = "owner:sana"
FOUNDER_LABEL = "owner:assaf"
OWNER_PREFIX = "owner:"
# linear-filer-label-lint.py: an automated filer marks its own output.
TRIAGE_LABEL = "needs-triage"
HOME_PROJECT = "kipi-system"
ALERT_MARKER = "kipi-alert-fingerprint"
DOR_HEADING = "Definition of Ready"
LANE_HOLD = "triage:held"
KEY_PREFIX = "stall-sweep/"
COMMENT_MARKER = "kipi-stall-sweep"
OPEN_TYPES = ("backlog", "unstarted", "started", "triage")

REGISTRY_REL = "hold-label-consumers.json"
# The labels ready() refuses, in ready()'s own order. parked is absent: since #663
# (ASK-4031) ready() sorts an expired park last instead of refusing it.
READY_LABEL_ORDER = ("owner:assaf", "owner:sana", "needs-scope", "blocked:capability", "step0:already-built",
                     "needs-live-check")

# Job state lives outside every checkout (separate-worktrees.md).
EVIDENCE_PATH = pathlib.Path.home() / ".local" / "state" / "kipi" / "stall-sweep" / "last-run.json"
# {project: {"since", "why"}}: when each project's preflight refusal began. One
# writer, this script under --apply. PR #689 review, major 1: repo-preflight.sh
# fails closed, so an expired gh token or one GitHub 5xx refuses every project,
# and filed at once that is a permanent ticket for a project never unreachable.
REFUSALS_PATH = EVIDENCE_PATH.parent / "refusals.json"

# linear-sync.py words that mean "could not look", never "nothing moves it" (PR #689
# review, major 2). test_a_read_failure_inside_started_hold_reason_is_unread_not_a_gap
# pins both against the real module with real ledger files.
# Only "no row" is a fact. No ledger file proves nothing: worker_history fails closed
# on it (linear-sync.py), and read as history it filed a gap whose text says the
# ledger "has no row for it" (PR #689 review r3, minor 1, reversing the r2 suggestion
# on the producer's own docstring). Unread exits 9, which launchd-health-check.py
# reads as a non-zero LastExitStatus and files as a fleet alert.
NO_HISTORY_PREFIXES = ("no worker history:",)
PR_UNREAD_PREFIX = "its PRs could not be read"

# Every reason that is not a hold label. `builder` is the ticket building the
# missing consumer, or None when nothing is, in which case the sweep files one.
REASONS = {
    "no-project": {
        "builder": "ASK-3959",
        "what": "No project and no Definition of Ready, so no repo's worker sees it and "
                "linear-dor-drafter.py skips it (no project). ASK-3959 builds the router.",
    },
    "outside-fleet-project": {
        "builder": None,
        "what": "Its project has no instance-registry.json row, so no fleet worker, drafter "
                "or owner sweep reaches it. Register the project or move the ticket.",
    },
    "unreachable-project": {
        "builder": None,
        "what": "Its project has no checkout the fleet worker may enter: no local checkout, "
                "or repo-preflight.sh has refused it for 24h or more. No rotation reaches it.",
    },
    "started-no-history": {
        "builder": None,
        "what": "Started, but the attempts ledger has no row for it, so the worker never "
                "releases it (linear-sync.py worker_history). Chief's stale_in_progress is "
                "the only by-age exit and it is cap-starved (audit row 36).",
    },
    "started-held": {
        "builder": None,
        "what": "Started and held by linear-sync.py started_hold_reason for a reason no "
                "job acts on.",
    },
    "lane-marker-unreadable": {
        "builder": None,
        "what": "Its lane marker (~/.config/kipi/lanes, lane-mark.py) cannot be read or names "
                "no expiry. linear-sync.py lane_marker fails closed on it, so the redrives "
                "hold the ticket with no end, and no lane is behind it.",
    },
    "alert-lane-refused": {
        "builder": None,
        "what": "A fleet alert that linear-alert-triage.py promotion_refusal refuses (each "
                "item names its refusal), and ready() refuses every alert (audit row 50).",
    },
    "other-owner": {
        "builder": None,
        "what": "Carries an owner:* label no fleet job works, and no owner:sana, so ready() "
                "refuses it and linear-owner-sweep.py leaves it (it has an owner).",
    },
    "pr-outside-pr-owner": {
        "builder": None,
        "what": "Open PR with no commit, review or check run in 24h, in a repo outside the "
                "dispatcher's set, so pr-owner.py never reads it (audit row 54).",
    },
    "pr-no-owner": {
        "builder": "ASK-3962",
        "what": "Open PR with no commit, review or check run in 24h. No PR owner registry "
                "names what moves it; ASK-3962 builds pr-owner.py.",
    },
}

TEAM_QUERY = 'query($k:String!){teams(filter:{key:{eq:$k}}){nodes{id}}}'
BOARD_QUERY = """query($t:ID!,$a:String){issues(filter:{team:{id:{eq:$t}},
 state:{type:{in:["unstarted","started"]}}},first:100,after:$a){
 nodes{id identifier title description updatedAt startedAt state{type name}
 project{name} labels{nodes{name}}}
 pageInfo{hasNextPage endCursor}}}"""
TEAM_LABELS_QUERY = """query($t:String!){team(id:$t){labels(first:250){nodes{id name}}}}"""
PROJECT_QUERY = 'query($n:String!){projects(filter:{name:{eq:$n}}){nodes{id name}}}'
KEYED_QUERY = """query($t:ID!,$k:String!){issues(filter:{team:{id:{eq:$t}},
 description:{contains:$k}},first:20){nodes{id identifier state{type} createdAt}}}"""
BUILDER_QUERY = """query($id:String!){issue(id:$id){id identifier state{type}
 comments(first:100){nodes{id body} pageInfo{hasNextPage}}}}"""
COMMENT_CREATE = """mutation($input:CommentCreateInput!){commentCreate(input:$input){success}}"""
COMMENT_UPDATE = """mutation($id:String!,$input:CommentUpdateInput!){commentUpdate(id:$id,input:$input){success}}"""

GITHUB_SLUG = re.compile(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")
PR_FIELDS = ("number,url,title,headRefName,isCrossRepository,createdAt,commits,reviews,statusCheckRollup,"
             "headRefOid,mergeable,isDraft,autoMergeRequest")   # the last four: approved_waits (ASK-3866, ASK-7787)
PR_LIMIT = 30
PR_MAX_PAGES = 20
PR_PAGE_QUERY = """
query($owner: String!, $name: String!, $limit: Int!, $cursor: String = null) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, first: $limit, after: $cursor,
                 orderBy: {field: CREATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        url
        title
        headRefName
        isCrossRepository
        createdAt
        headRefOid
        mergeable
        isDraft
        autoMergeRequest { enabledAt }
        commits(last: 1) { nodes { commit { committedDate } } }
        reviews(last: 100) { nodes { submittedAt } }
        statusCheckRollup: commits(last: 1) {
          nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
            __typename
            ... on StatusContext { context state targetUrl createdAt description }
            ... on CheckRun {
              name
              checkSuite { workflowRun { workflow { name } } }
              status
              conclusion
              startedAt
              completedAt
              detailsUrl
            }
          } } } } }
        }
      }
    }
  }
}
"""

# KILLED REVIEW STUBS (ASK-7321). pr-review-agent.sh renames a verdict-less review to
# <name>.no-verdict in retire_unverdicted_review, but only when the run reaches that
# line. A run killed mid-engine never does: its .md keeps only the fleet_api_key
# billing line (or nothing), the caller that would have paged "review produced no
# verdict" died with it, and the stub still counts as a round (review_round globs
# *.md). chief #597 round 5 (2026-12-16 16:06) was one; December held 34, 4 chief.
# WHY THE READER, NOT THE WRITER: a fix inside the review needs the killed process to
# run cleanup, which is the one thing it cannot do. WHY HERE: this sweep is the hourly
# stall net and already files its lines through slack-notify.sh.
REVIEWS_DIR = pathlib.Path(os.environ.get("KIPI_PR_REVIEWS_DIR") or
                           pathlib.Path.home() / ".config" / "kipi" / "pr-reviews")
NO_VERDICT_SUFFIX = ".no-verdict"
# A review's engine writes <review>.live with its PID before the engine starts and
# removes it when run_engine returns. A live PID is proof a long-running review
# still owns its output, so age alone never condemns it. A killed run leaves the
# marker behind; a dead PID is what lets the sweep read it as a stub.
LIVE_SUFFIX = ".live"
# A run without a marker (every stub from before this marker shipped) is judged by
# age: a live review owns its file until run_bounded kills it at KIPI_REVIEW_TIMEOUT
# (default 2400s, no upper bound per run), and 3h is past any timeout the fleet has
# used, so a markerless file this old has no writer left. New runs do not rely on it.
STUB_MIN_AGE_HOURS = 3
# The first run must not mint a wall from a month of history; older stubs belong to
# PRs that moved on. 72h covers a weekend with no run.
STUB_WINDOW_HOURS = 72
MAX_STUB_LINES = 10
REVIEW_ROUND_NAME = re.compile(r"^(?P<key>(?:(?P<slug>.+)__)?pr-(?P<pr>\d+))-\d{8}-\d{6}\.md$")
# "No verdict line": nothing the reviewer wrote parses. A real review carries a
# complete findings block (a verdict is derived from it) or a stated verdict; a
# killed run carries neither. The complete-block check matters: a stream cut after
# "FINDINGS:" has a findings line and no verdict, and its unclosed block derives
# nothing (review-severity's findings_block reads a complete block or nothing).
_HAS_VERDICT = re.compile(r"(?ims)^\W*(?:findings\b.*^\W*end findings\b|verdict\b)")

# STUCK PRs (ASK-6798). Founder, 2026-12-10: "You are not allowed to let PRs just
# sit stuck. They need to be fixed, or at the very least, you need to report them."
# Measured that day: 26 PRs idle over 24h, and this sweep named "pr-owner.py" as
# the consumer of each one in pr-owner's set, while pr-owner called every PR under
# 48h "young" and review-redrive's only caller (kipi-dispatch.sh) exited on the
# api-keys pause every tick. A claimed owner that has not moved the PR in 24h is
# not an owner. Only a live lane marker or a live worker claim on its ticket is.
MAX_PR_LINES = 30   # per run; the rest file next hour, the sink digests past its budget
NO_DISPATCH_FILE = ".kipi-no-dispatch"
# One writer: this script under --apply. Never a tracked file (separate-worktrees.md).
# Resolved per call from HOME, so a suite that sandboxes HOME never reads the live one.
PR_LINES_PATH = None
SANA_HEAD = re.compile(r"^sana/(ask-\d+)", re.I)
ASK_ID = re.compile(r"\b(ASK-\d+)\b", re.I)
SEARCH_LIMIT = 200


# ---------------------------------------------------------------------------
# the pure half
# ---------------------------------------------------------------------------

def _ts(stamp):
    if not stamp:
        return None
    try:
        t = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    # A naive stamp reads as UTC. Compared against an aware `now` it raised TypeError
    # in an unguarded call, and the hourly run wrote nothing (PR #689 review r3, nit).
    return t if t.tzinfo is not None else t.replace(tzinfo=timezone.utc)


def idle_hours(stamps, now: datetime):
    """Hours since the newest of `stamps`, or None when none parses."""
    seen = [t for t in (_ts(s) for s in stamps) if t is not None]
    if not seen:
        return None
    return (now - max(seen)).total_seconds() / 3600.0


def first_starts(log_path, saved: dict, tickets, prs) -> dict:
    """{ASK-N: first start, ISO UTC} from the earliest source that names one.

    The worker log is the only file read here. Its later starts never replace an
    earlier one, so a restart cannot make a stuck ticket young again. A ticket
    with no saved value, log line, startedAt or PR createdAt is absent.
    """
    found = {}
    id_re = re.compile(r"ASK-\d+$", re.I)

    def offer(ident, stamp):
        ident = str(ident or "").upper()
        when = _ts(stamp)
        if when is None or not id_re.fullmatch(ident):
            return
        if ident not in found or when < found[ident][0]:
            found[ident] = (when, str(stamp))

    for ident, stamp in (saved or {}).items():
        offer(ident, stamp)
    try:
        log = open(log_path, "rb")
    except FileNotFoundError:
        log = None
    if log is not None:
        with log:
            for line in log:
                m = re.match(rb"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) start (ASK-\d+) on ", line)
                if m:
                    offer(m.group(2).decode(), m.group(1).decode())
    for ticket in tickets or []:
        offer(ticket.get("identifier"), ticket.get("startedAt"))
    for pr in prs or []:
        offer(pr_issue(pr), pr.get("createdAt"))
    return {ident: stamp for ident, (_when, stamp) in found.items()}


def label_names(issue: dict) -> set:
    return {(n.get("name") or "").strip() for n in ((issue.get("labels") or {}).get("nodes") or [])}


def project_of(issue: dict):
    return ((issue.get("project") or {}).get("name") or "").strip() or None


def is_alert(issue: dict) -> bool:
    """The writer's structural form, as linear-worker.sh is_fleet_alert reads it."""
    for chunk in (issue.get("description") or "").split("<!--")[1:]:
        head = chunk.split("-->", 1)[0].strip()
        if head.split(":", 1)[0].strip() == ALERT_MARKER:
            return True
    return False


def named(text: str) -> tuple:
    return ("consumer", text)


def gap(reason: str, builder, what: str, why=None) -> tuple:
    """`why`, when given, is this item's own cause, shown on its line in the gap comment."""
    val = {"reason": reason, "builder": builder, "what": what}
    if why:
        val["why"] = why
    return ("gap", val)


def from_registry_row(label: str, row: dict) -> tuple:
    """A hold-label row to a verdict. A person is never a consumer (the table's rule)."""
    if row.get("consumer"):
        c = row["consumer"]
        return named(f"{pathlib.Path(c['path']).name} ({c['job']})")
    if row.get("outside_consumer"):
        c = row["outside_consumer"]
        return named(f"{c['repo']} {c['path']} ({c['job']})")
    m = row.get("missing") or {}
    return gap(f"label-{label.replace(':', '-')}", m.get("ticket"), m.get("what") or "")


def classify_ticket(issue: dict, ctx: dict) -> tuple:
    """("consumer", text) | ("gap", {...}) | ("skip", why). Pure; ctx is precomputed.

    ctx keys: rows (hold-label table rows), fleet (board names), home (the skeleton's
    board name), refusal {project: "" reachable | why not}, started {identifier:
    (class, text)} for started tickets, lanes {identifier: ("live" | "unreadable",
    text)} from lane_classes, refused_hours {project: hours refused}, alert_refusal
    (linear-alert-triage.py promotion_refusal, or None when it could not be loaded).
    """
    labels = label_names(issue)
    proj = project_of(issue)
    if proj is not None and proj in ctx.get("archived", ()):
        return ("skip", "the archived engagement (RULE-2026-10-23-B)")
    # Before every label: a live lane moves the ticket whatever it carries. A lane
    # writes no attempts-ledger row, so without this its started ticket reads as
    # started-no-history and files a ticket to build a consumer that is already on it.
    lane = (ctx.get("lanes") or {}).get(issue.get("identifier"))
    if lane:
        if lane[0] == "live":
            return named(f"the interactive lane that holds it ({lane[1]})")
        return gap("lane-marker-unreadable", None, REASONS["lane-marker-unreadable"]["what"])
    if proj is not None and proj not in ctx["fleet"]:
        return gap("outside-fleet-project", None, REASONS["outside-fleet-project"]["what"])
    rows = ctx["rows"]
    owners = {l for l in labels if l.lower().startswith(OWNER_PREFIX)}
    # ready() refuses an alert before it reads any label (linear-worker.sh
    # is_fleet_alert), so an alert's only consumer is the alert lane. PR #689 review,
    # minor 3: walked after the labels, an alert with needs-scope named the DoR
    # drafter, which refuses alerts too. The lane is asked, never copied.
    if is_alert(issue):
        if LANE_HOLD in labels and LANE_HOLD in rows:
            return from_registry_row(LANE_HOLD, rows[LANE_HOLD])
        refuse = ctx.get("alert_refusal")
        if refuse is None:
            return ("skip", "alert: linear-alert-triage.py promotion_refusal not read this run")
        if not owners and (rows.get(OWNER_LABEL) or {}).get("consumer"):
            # The owner sweep labels an ownerless ticket owner:sana first, so the lane
            # is asked about the ticket as the owner sweep will leave it.
            nodes = list(((issue.get("labels") or {}).get("nodes")) or []) + [{"name": OWNER_LABEL}]
            why = refuse(dict(issue, labels={"nodes": nodes}))
            if why is None:
                first = from_registry_row(OWNER_LABEL, rows[OWNER_LABEL])[1]
                return named(f"{first}, then linear-alert-triage.py (com.kipi.linear-alert-triage)")
        else:
            why = refuse(issue)
            if why is None:
                return named("linear-alert-triage.py (com.kipi.linear-alert-triage)")
        # PR #689 review r2, minor 3: a hold label whose row is a known gap keeps that
        # row's builder (ASK-3960, ASK-3961), and every other refusal carries the
        # lane's own words to the item line, so the gap ticket names the real blocker.
        for label in READY_LABEL_ORDER:
            row = rows.get(label) or {}
            if row.get("missing") and row.get("refused_when") == "present" and label in labels:
                return from_registry_row(label, row)
        return gap("alert-lane-refused", None, REASONS["alert-lane-refused"]["what"], why=why)
    for label in READY_LABEL_ORDER:
        row = rows.get(label)
        if row is None:
            continue
        hit = (label in labels) if row.get("refused_when") == "present" else (label not in labels)
        if not hit:
            continue
        if label == OWNER_LABEL and owners - {FOUNDER_LABEL}:
            # Owned, just not by Sana: the owner sweep only labels a ticket with none.
            return gap("other-owner", REASONS["other-owner"]["builder"],
                       REASONS["other-owner"]["what"])
        return from_registry_row(label, row)
    desc = issue.get("description") or ""
    if proj is None:
        if DOR_HEADING in desc:
            return named("linear-route.py (com.kipi.linear-triage-health) sets the project "
                         "from its Definition of Ready")
        return gap("no-project", REASONS["no-project"]["builder"], REASONS["no-project"]["what"])
    if proj != ctx["home"]:
        refusal = ctx["refusal"].get(proj)
        if refusal is None or refusal:
            hours = (ctx.get("refused_hours") or {}).get(proj)
            if hours is None or hours < IDLE_HOURS:
                return ("skip", f"{proj}: refused under {IDLE_HOURS}h, so it may be a blip "
                                f"({refusal or 'not preflighted'})")
            return gap("unreachable-project", None, REASONS["unreachable-project"]["what"])
    if (issue.get("state") or {}).get("type") == "started":
        cls, text = ctx["started"].get(issue.get("identifier"), ("unread", ""))
        if cls == "unread":
            # Never a gap: a failed read is not "nothing moves it". The run already
            # reports itself incomplete (exit 9).
            return ("skip", "started: hold reason not read this run")
        if cls == "released":
            if DOR_HEADING not in desc:
                return named("linear-dor-drafter.py (com.kipi.linear-dor)")
            return named("linear-worker.sh started_open() (com.kipi.dispatch)")
        if cls == "claim":
            return named(f"the live worker run on its tree ({text})")
        if cls == "pr":
            return named(f"its open PR, which the PR half of this sweep tracks ({text})")
        if cls == "history":
            return gap("started-no-history", None, REASONS["started-no-history"]["what"])
        return gap("started-held", None, REASONS["started-held"]["what"])
    if DOR_HEADING not in desc:
        return named("linear-dor-drafter.py (com.kipi.linear-dor)")
    return named("linear-worker.sh ready() (com.kipi.dispatch)")


def pr_last_activity(pr: dict) -> list:
    """The three signals the DoR names: commit, review, check run. Never a comment:
    a redrive that posts "still failing" every tick is not progress."""
    stamps = [pr.get("createdAt")]
    commits = pr.get("commits") or []
    if commits:
        stamps.append((commits[-1] or {}).get("committedDate"))
    stamps += [(r or {}).get("submittedAt") for r in (pr.get("reviews") or [])]
    for c in pr.get("statusCheckRollup") or []:
        stamps.append((c or {}).get("completedAt") or (c or {}).get("startedAt"))
    return stamps


def classify_pr(pr: dict, owned) -> tuple:
    """`owned`: the slugs pr-owner.py moves, or None while pr-owner.py is not on this tree.

    WHY NOT "sana/ HAS A MOVER". A sana/ head has redrives, but a capped-out or
    escalated one is skipped by both (audit rows 22, 26), so that claim is false
    often enough to hide the PRs that matter. pr-owner.py (ASK-3962) is the by-age
    exit for every open PR in the dispatcher's set, whatever its branch, so its set
    is the answer, read from pr-owner.py itself so the two cannot drift.
    """
    if owned is None:
        return gap("pr-no-owner", REASONS["pr-no-owner"]["builder"], REASONS["pr-no-owner"]["what"])
    if (pr.get("repo") or "").lower() in owned:
        return named("pr-owner.py (com.kipi.pr-owner, hourly)")
    return gap("pr-outside-pr-owner", None, REASONS["pr-outside-pr-owner"]["what"])


def plan(tickets: list, prs: list, ctx: dict, now: datetime) -> dict:
    """The whole decision for one run. Pure: no network, no clock of its own."""
    out = {"named": [], "gaps": {}, "skipped": 0, "fresh": 0}
    items = []
    for t in tickets:
        h = idle_hours([t.get("updatedAt")], now)
        if h is None or h < IDLE_HOURS:
            out["fresh"] += 1
            continue
        items.append((f"ticket {t.get('identifier')}", t.get("title") or "", h,
                      classify_ticket(t, ctx)))
    for pr in prs:
        h = idle_hours(pr_last_activity(pr), now)
        if h is None or h < IDLE_HOURS:
            out["fresh"] += 1
            continue
        items.append((f"PR {pr.get('repo')}#{pr.get('number')}", pr.get("headRefName") or "",
                      h, classify_pr(pr, ctx.get("pr_owned"))))
    for ref, title, h, (kind, val) in items:
        line = f"{ref} ({title[:60]}), idle {int(h)}h"
        if kind == "skip":
            out["skipped"] += 1
        elif kind == "consumer":
            out["named"].append(f"{line}: {val}")
        else:
            g = out["gaps"].setdefault(val["reason"], {"builder": val["builder"],
                                                       "what": val["what"], "items": [],
                                                       "refs": []})
            g["items"].append(f"{line}: {val['why'][:120]}" if val.get("why") else line)
            g["refs"].append(ref)
            # The digest key is the ref plus its cause, never the line: the line's
            # "idle Nh" ticks every run, while a changed cause must rewrite the comment
            # (PR #689 review r3, minor 2: keyed on refs alone, it kept the first cause).
            g.setdefault("keys", []).append(f"{ref}|{val.get('why') or ''}")
    for g in out["gaps"].values():
        g["items"].sort()
        g["refs"].sort()
    out["status"] = "red" if out["gaps"] else "green"
    return out


def pr_key(pr: dict) -> str:
    return f"{pr.get('repo')}#{pr.get('number')}"


def pr_issue(pr: dict):
    """The PR's ticket: its sana/ask-N head first, else an ASK-N in its title."""
    m = SANA_HEAD.match(pr.get("headRefName") or "")
    if m:
        return m.group(1).upper()
    m = ASK_ID.search(pr.get("title") or "")
    return m.group(1).upper() if m else None


def last_activity(pr: dict):
    seen = [t for t in (_ts(s) for s in pr_last_activity(pr)) if t is not None]
    return max(seen) if seen else None


def stuck_why(pr: dict, hours: float, ctx: dict) -> str:
    """Why no consumer took this PR, in words Sana can act on without opening the sweep."""
    issue = pr_issue(pr) or "its ticket"
    why = (f"no commit, review or check run in {int(hours)}h, and no lane marker or live "
           f"worker run on {issue}")
    fixer = (ctx.get("fixers") or {}).get(pr_key(pr))
    if fixer:
        why += f"; {fixer}, yet nothing ran it"
    elif pr.get("repo") in (ctx.get("fixers_unread") or ()):
        # PR #1085 review, minor 4: a failed probe is not "nothing selects it", and
        # the Linear line is permanent.
        why += "; review-redrive.py could not be read for its repo this run"
    else:
        why += "; neither review-redrive.py nor cap-ladder.py selects it"
    return why


_AW: list = []


def waits_on_github(pr: dict, reviews) -> str:
    """"PR #N waits on GitHub: ..." when it is approved at its current head (ASK-3866), or "".

    The sweep read no approval at all: a PR approved at its head whose merge GitHub holds
    (a required check that never reports) went idle and got its line. The line names
    that wait instead of calling the PR stuck on a script. `reviews` comes from ctx,
    so a test that names no verdict dir reads none.
    """
    if not reviews:
        return ""
    if not _AW:
        spec = importlib.util.spec_from_file_location("approved_waits_for_stall_sweep", HERE / "approved_waits.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _AW.append(mod)
    aw = _AW[0]
    line = aw.waits_on(aw.record(reviews, pr.get("repo") or "", pr.get("number")), pr.get("headRefOid") or "",
                       pr.get("mergeable") or "UNKNOWN", aw.ci_word(pr.get("statusCheckRollup")),
                       draft=bool(pr.get("isDraft")), rollup=pr.get("statusCheckRollup") or [],
                       auto_merge=pr.get("autoMergeRequest"))
    return f"PR #{pr.get('number')} {aw.kept_word(line)}: {line}" if line else ""


def next_step(issue, ticket_or_None, issue_prs, ctx, now) -> tuple:
    """(kind, text) naming the one script or person that moves an overdue ticket.

    Pure. `ctx` supplies owners, fixers, reviews and pr_owned; issue_prs are this
    ticket's open PRs. The first answer wins, in the order a human would ask.
    """
    ticket = ticket_or_None
    if ticket is not None and FOUNDER_LABEL in label_names(ticket):
        return "founder-held", "owner:assaf: left alone"
    owner = (ctx.get("owners") or {}).get(issue)
    if owner:
        return "in-hand", owner
    prs = sorted(issue_prs or [],
                 key=lambda p: _ts(p.get("createdAt")) or datetime.min.replace(tzinfo=timezone.utc),
                 reverse=True)
    for pr in prs:
        line = waits_on_github(pr, ctx.get("reviews"))
        if line:
            return "merge", "pr-owner.py merges or names the wait: " + line
        fixer = (ctx.get("fixers") or {}).get(pr_key(pr))
        if fixer:
            return "repair", fixer
        if (pr.get("repo") or "").lower() in (ctx.get("pr_owned") or ()):
            return "pr-owner", "pr-owner.py (com.kipi.pr-owner, hourly)"
    if prs:
        return "no-script", f"no script takes PR {pr_key(prs[0])}"
    kind, val = classify_ticket(ticket or {}, ctx)
    if kind == "consumer":
        return "ticket", val
    if kind == "skip":
        return "outside", val
    return "no-script", val["reason"]


def overdue(tickets, prs, starts, ctx, now) -> list:
    """Rows for every open ticket or PR ticket id whose first start is over 72h old.

    A ticket is read from `tickets` whole, not only when it is idle: a ticket can
    start, stop and start again while updatedAt stays fresh. PRs with no ticket id
    count by their own createdAt, one row each, under issue "".
    """
    tickets = list(tickets or [])
    prs = list(prs or [])
    by_id = {t.get("identifier"): t for t in tickets if t.get("identifier")}
    pr_ids = {pr_issue(pr) for pr in prs if pr_issue(pr)}
    rows = []
    for issue in set(by_id) | pr_ids:
        start = _ts((starts or {}).get(issue))
        if start is None:
            continue
        age = (now - start).total_seconds() / 3600.0
        if age <= OVERDUE_HOURS:
            continue
        issue_prs = [pr for pr in prs if pr_issue(pr) == issue]
        kind, text = next_step(issue, by_id.get(issue), issue_prs, ctx, now)
        rows.append((age, {"issue": issue, "hours": int(age), "prs": [pr_key(pr) for pr in issue_prs],
                           "kind": kind, "next": text}))
    for pr in prs:
        if pr_issue(pr):
            continue
        start = _ts(pr.get("createdAt"))
        if start is None:
            continue
        age = (now - start).total_seconds() / 3600.0
        if age <= OVERDUE_HOURS:
            continue
        kind, text = next_step("", None, [pr], ctx, now)
        rows.append((age, {"issue": "", "hours": int(age), "prs": [pr_key(pr)],
                           "kind": kind, "next": text}))
    rows.sort(key=lambda row: (-row[0], row[1]["issue"], row[1]["prs"]))
    return [row for _age, row in rows]


def _entry_verdict(pr: dict, entry: dict, owner: str, now: datetime, kept: str = "") -> tuple:
    """("clear" | "keep", why) for a PR that already has its line.

    Nothing here closes. An entry with no movement keeps its line whatever its age
    (RULE-2026-12-23-NOPRCOUNT), and the line names the next step every hour.
    """
    line_at = _ts(entry.get("line_at"))
    if line_at is None:
        return "clear", "unreadable line time; the next idle run files it again"
    if owner:
        return "clear", f"owned since its line ({owner})"
    act = last_activity(pr)
    if act is not None and act > line_at:
        return "clear", "a commit, review or check run since its line"
    # A line of any age stays: a PR never closes by age (RULE-2026-12-23-NOPRCOUNT).
    why = f"line {entry.get('linear') or '?'} stands, nothing moved the PR since"
    if kept:
        # Its line stays open on Sana's board: that line, and the worker's WIP backstop,
        # are what end an approved PR GitHub never merges. CI red makes kept "" again.
        why += f"; {kept}"
    return "keep", why


def plan_pr_lines(prs: list, state: dict, ctx: dict, now: datetime) -> dict:
    """The stuck-PR decision for one run. Pure.

    ctx keys: owners {ASK-N: text} (live lanes and claims), fixers {key: text},
    repos_read (slugs whose PRs were read). An entry is cleared only when its repo
    was read: an unread repo is not "no longer open". No verdict closes a PR.
    """
    out = {"file": [], "clear": [], "keep": [], "owned": [], "fresh": 0}
    owners = ctx.get("owners") or {}
    listed = {pr_key(p) for p in prs}
    excluded = ctx.get("excluded") or {}
    for key in sorted(state):
        repo = (state[key] or {}).get("repo")
        if key in listed:
            continue
        if repo in excluded:
            out["clear"].append((key, f"its repo is excluded: {excluded[repo]}"))
        elif repo in (ctx.get("repos_read") or ()):
            out["clear"].append((key, "no longer open"))
    for pr in prs:
        key = pr_key(pr)
        owner = owners.get(pr_issue(pr) or "", "")
        if key in state:
            verdict, why = _entry_verdict(pr, state[key], owner, now,
                                          kept=waits_on_github(pr, ctx.get("reviews")))
            out[verdict].append((key, why))
            continue
        hours = idle_hours(pr_last_activity(pr), now)
        if hours is None or hours < IDLE_HOURS:
            out["fresh"] += 1
        elif owner:
            out["owned"].append((key, owner))
        else:
            out["file"].append((pr, stuck_why(pr, hours, ctx)))
    return out


def pr_line_text(pr: dict, why: str, ref: str) -> str:
    """THE stuck-PR line. `ref` is pr-owner.py alert_ref: the sink's fingerprint drops
    slugs and digits, so without it every PR line dedups into the first one's ticket."""
    issue = pr_issue(pr) or "its ticket"
    return (f"stall-sweep: {pr.get('repo')} PR #{pr.get('number')} ({pr.get('url')}) is stuck: "
            f"{why}. Fix it, merge it or close it, and record why on the PR. Push to it, or run "
            f"lane-mark.py start {issue} --pr {pr.get('repo')}#{pr.get('number')}, to keep it. "
            f"The PR stays open: stall-sweep.py (com.kipi.stall-sweep) names its next step "
            f"every hour (ASK-6798, RULE-2026-12-23-NOPRCOUNT). Dedup key {ref}.")


def set_digest(refs: list) -> str:
    # Over the item REFS, never the lines: a line carries "idle Nh", which ticks every
    # run, and a digest over it would rewrite the comment hourly for an unchanged set.
    return hashlib.sha1("\n".join(sorted(refs)).encode()).hexdigest()[:12]


def gap_digest(g: dict) -> str:
    """The digest of a gap: its ref|cause keys, or its refs when no cause was kept."""
    return set_digest(g.get("keys") or g["refs"])


def gap_comment(reason: str, g: dict, ticket: str) -> str:
    """THE body on a gap ticket. One producer, so the marker lookup reads what it writes."""
    shown = g["items"][:MAX_LISTED]
    more = len(g["items"]) - len(shown)
    lines = "\n".join(f"- {i}" for i in shown) + (f"\n- and {more} more" if more > 0 else "")
    return (f"<!-- {COMMENT_MARKER}: {reason} set={gap_digest(g)} -->\n"
            f"**Stalled 24h or more with no consumer: {len(g['items'])}.** "
            f"stall-sweep.py (com.kipi.stall-sweep, hourly) lists them here and rewrites "
            f"this comment when the set changes.\n\n"
            f"Why nothing moves them: {g['what']}\n\n"
            f"This ticket ({ticket}) builds the consumer. When it ships, the sweep stops "
            f"listing them.\n\n{lines}")


def gap_issue_payload(reason: str, g: dict, team_id: str, label_ids: list, project_id) -> dict:
    """A filed gap ticket. No Definition of Ready on purpose: a DoR a script writes is
    hollow. It is in kipi-system, so linear-dor-drafter.py drafts one at 03:00 and
    the fleet worker builds the consumer."""
    body = (f"<!-- kipi-key: {KEY_PREFIX}{reason} -->\n\n"
            f"stall-sweep.py found work idle 24h or more that no consumer moves "
            f"(ASK-4019). Reason `{reason}`: {g['what']}\n\n"
            f"Outcome: a job that moves this class of item, so the sweep stops listing "
            f"it. The current items are in the {COMMENT_MARKER} comment below, rewritten "
            f"when the set changes.\n\n"
            f"Next step: linear-dor-drafter.py (com.kipi.linear-dor, 03:00) drafts the "
            f"Definition of Ready, then the fleet worker (com.kipi.dispatch) can pick it.")
    payload = {"title": f"Stall sweep: {len(g['items'])} item(s) idle 24h with no consumer ({reason})"[:250],
               "description": body, "teamId": team_id, "labelIds": label_ids}
    payload["description"] = _exec_ticket_gate().ensure(
        payload["title"], payload["description"], defect=True,
        check_hint="stall-sweep.py runs hourly and stops listing this class of item.")
    if project_id:
        payload["projectId"] = project_id
    return payload


def marker_comment(nodes: list, reason: str):
    needle = f"<!-- {COMMENT_MARKER}: {reason} "
    for n in nodes:
        if needle in (n.get("body") or ""):
            return n
    return None


def pick_keyed(nodes: list):
    """(open issue, canceled issue) among the keyed tickets, newest first."""
    nodes = sorted(nodes, key=lambda n: n.get("createdAt") or "", reverse=True)
    opened = next((n for n in nodes if (n.get("state") or {}).get("type") in OPEN_TYPES), None)
    canceled = next((n for n in nodes if (n.get("state") or {}).get("type") == "canceled"), None)
    return opened, canceled


def repo_slug(remote: str):
    m = GITHUB_SLUG.search((remote or "").strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def track_refusals(prev, refusal: dict, now: datetime) -> tuple:
    """(new state, {project: hours refused}) from the last state and this run's refusals.

    The clock runs while a project stays refused, whatever the reason: an expired
    token that turns into a hook-parity gap is still a project nobody enters. It
    stops when the project is seen reachable. A project not preflighted this run
    keeps its clock, because not checked is not recovered, but only while it was
    seen refused within IDLE_HOURS (PR #689 review r2, minor 1): a project with no
    idle ticket is never preflighted, so a carried row froze its `since`, and the
    next one-hour blip read as 121h and filed at once. A row that cannot be read,
    or was not seen lately, starts the clock now: the gap waits, it is never minted.
    """
    prev = prev if isinstance(prev, dict) else {}

    def recent(row) -> bool:
        seen = _ts(row.get("last_seen")) if isinstance(row, dict) else None
        return seen is not None and timedelta(0) <= now - seen <= timedelta(hours=IDLE_HOURS)

    prev = {p: r for p, r in prev.items() if recent(r)}
    state = {p: r for p, r in prev.items() if p not in refusal}
    hours = {}
    stamp = now.isoformat(timespec="seconds")
    for proj, why in refusal.items():
        if not why:
            continue
        row = prev.get(proj)
        since = _ts(row.get("since")) if row else None
        if since is None or since > now:
            since = now
        state[proj] = {"since": since.isoformat(timespec="seconds"), "last_seen": stamp, "why": why}
        hours[proj] = (now - since).total_seconds() / 3600.0
    return state, hours


def preflight_refusal(rc: int, output: str) -> str:
    """"" when the gate lets a dispatcher in, else the failed check names, as the
    worker reports them (linear-worker.sh REFUSED_IN)."""
    if rc == 0:
        return ""
    names = [ln[5:].split(":", 1)[0] for ln in output.splitlines() if ln.startswith("FAIL ")]
    return "preflight refuses: " + (",".join(names) or "refused")


# ---------------------------------------------------------------------------
# the network half
# ---------------------------------------------------------------------------

def _load_sync():
    """linear-sync.py owns the transport and started_hold_reason."""
    spec = importlib.util.spec_from_file_location("linear_sync", HERE / "linear-sync.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fetch_board(sync, team_key: str) -> tuple:
    team_id = sync.graphql(TEAM_QUERY, {"k": team_key})["teams"]["nodes"][0]["id"]
    issues, after = [], None
    while True:
        page = sync.graphql(BOARD_QUERY, {"t": team_id, "a": after})["issues"]
        issues += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    return issues, team_id


def started_classes(sync, issues: list, state_dir: str) -> dict:
    """{identifier: (class, text)} for started tickets, asked of started_hold_reason.

    The class is read by equality with the same module's own answers where it can
    be: "" released it, worker_history's text is no history, live_claim's text is a
    live run, open_prs' line is an open PR. Two answers mean "could not look" and
    are "unread", skipped and reported, never a gap (PR #689 review, major 2): a
    worker_history answer other than its no-row answer (no ledger file, a torn
    ledger, a non-object), and a failed PR read, which started_hold_reason folds
    into its own prose.
    """
    out = {}
    for i in issues:
        if (i.get("state") or {}).get("type") != "started":
            continue
        ident = i.get("identifier") or ""
        why = sync.started_hold_reason(i, state_dir=state_dir)
        if why == "":
            out[ident] = ("released", "")
        elif why == sync.worker_history(state_dir, ident):
            out[ident] = ("history" if why.startswith(NO_HISTORY_PREFIXES) else "unread", why)
        elif why == sync.live_claim(os.path.join(state_dir, "worktrees"), ident):
            out[ident] = ("claim", why)
        elif why.startswith("open PR "):
            out[ident] = ("pr", why[len("open PR "):])
        elif why.startswith(PR_UNREAD_PREFIX):
            out[ident] = ("unread", why)
        else:
            out[ident] = ("held", why)
    return out


def _load_alert_triage():
    """linear-alert-triage.py, for promotion_refusal: the alert lane's own refusal."""
    spec = importlib.util.spec_from_file_location("alert_triage_for_stall_sweep",
                                                  HERE / "linear-alert-triage.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LANE_LIVE_PREFIX = "lane marker: "


def lane_classes(sync, identifiers) -> dict:
    """{identifier: ("live" | "unreadable", text)} for tickets a lane marker names.

    Asked of linear-sync.py lane_marker, the reader the redrives use (ASK-4095), so
    the sweep and the redrives agree on which lanes are live. "" (no marker, or an
    expired one) is no lane. Its live answer opens with LANE_LIVE_PREFIX and every
    fail-closed answer does not; test_lane_answers_are_read_from_the_real_lane_marker
    pins that split against the function itself, with real marker files.
    """
    out = {}
    for ident in identifiers:
        why = sync.lane_marker(ident)
        if why:
            out[ident] = ("live" if why.startswith(LANE_LIVE_PREFIX) else "unreadable", why)
    return out


class ArchiveGuardMissing(RuntimeError):
    """No hook to ask, so nothing may be read: the same refusal pr-owner.py makes."""


def archive_guard() -> pathlib.Path:
    # HOME is the seam, not a KIPI_* knob: a variable would be a documented way to
    # aim the guard at /bin/true (pr-owner.py, rearm-degraded-approvals.sh).
    return pathlib.Path.home() / ".claude" / "hooks" / "ps-archive-deny.sh"


def archived(path: str, label: str, run=subprocess.run) -> bool:
    """Ask the founder's hook, never a copy of its pattern. Any doubt is a deny."""
    guard = archive_guard()
    if not guard.is_file():
        raise ArchiveGuardMissing(f"{guard} is missing")
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": f"ls {path} {label}"}})
    env = {k: v for k, v in os.environ.items() if k != "ALLOW_PS_ARCHIVE"}
    try:
        p = run(["bash", str(guard)], input=payload, capture_output=True, text=True,
                timeout=30, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ArchiveGuardMissing(f"{guard} did not answer ({type(exc).__name__})") from None
    out = (p.stdout or "").replace(" ", "")
    if p.returncode == 0 and not out.strip():
        return False
    if p.returncode == 0 and '"permissionDecision":"deny"' in out:
        return True
    # ASK-4213, fail closed AND loud: a crash, hang or garbage refuses the run
    # (the caller at the ArchiveGuardMissing handler reports it), instead of
    # dropping every repo as archived and exiting 0 on an empty sweep.
    raise ArchiveGuardMissing(f"{guard} crashed or answered garbage (rc {p.returncode})")


def pr_owner_set():
    """The slugs pr-owner.py moves, or None while it (and its job) are not on this tree."""
    if not ((HERE / "pr-owner.py").is_file() and (HERE / "com.kipi.pr-owner.plist").is_file()):
        return None
    mod = _load_pr_owner()
    try:
        rows, targets = mod.fleet_repos(mod.ROOT)
    except SystemExit as exc:  # pr-owner refuses with SystemExit; here that is a failed read
        raise RuntimeError(str(exc)) from None
    out = set()
    for _name, path, _remote in rows:
        if (pathlib.Path(path) / ".kipi-no-dispatch").exists():
            continue  # pr-owner skips a repo behind its kill switch
        slug = mod.slug_for(mod.ROOT, path, targets)
        if slug:
            out.add(slug.lower())
    return out


def reachability(facts: dict, projects: set, run=subprocess.run) -> dict:
    """{project: "" | why not}, repo-preflight.sh once per project (worker parity)."""
    local = linear_registry.local_by_project(facts)
    out = {}
    for proj in sorted(projects):
        row = local.get(proj)
        if row is None:
            out[proj] = "no local checkout"
            continue
        p = run(["bash", str(HERE / "repo-preflight.sh"), row["path"], row.get("remote") or ""],
                capture_output=True, text=True)
        out[proj] = preflight_refusal(p.returncode, (p.stdout or "") + (p.stderr or ""))
    return out


_PR_OWNER = None


def _load_pr_owner():
    """pr-owner.py, once: its alert_ref and filed_ticket are the sink contract (PR #659)."""
    global _PR_OWNER
    if _PR_OWNER is None:
        spec = importlib.util.spec_from_file_location("pr_owner_for_stall_sweep", HERE / "pr-owner.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PR_OWNER = mod
    return _PR_OWNER


def board_projects(reg: dict, facts: dict) -> set:
    """The board projects a fleet worker can reach: every public registry row, plus
    every private overlay row registry_facts already merged into local_repos.

    WHY THE OVERLAY. kipi-dispatch.sh fleet_candidates reads ~/.config/kipi/
    dispatch-targets.json, and Chief is a dispatch target only there (a public repo
    cannot name a private one). Read from the public file alone, every Chief ticket
    classified as outside-fleet-project, "no fleet worker reaches it", which is false
    (ASK-7321, once the Chief skip was removed)."""
    out = {linear_registry.linear_project(r) for r in linear_registry._rows(reg)}
    out |= {r.get("project") or "" for r in facts.get("local_repos") or []}
    return out - {""}


def fleet_repos(facts: dict, run=subprocess.run, is_archived=None, paths=None) -> tuple:
    """(github slugs to list PRs in, rows with no readable remote). The archived
    engagement is never read. `paths`, when given, gets {slug: path}."""
    slugs, unread = set(), []
    for row in facts.get("local_repos") or []:
        if is_archived is not None and is_archived(row["path"], row.get("project") or ""):
            continue
        remote = row.get("remote") or ""
        if not remote:
            p = run(["git", "-C", row["path"], "remote", "get-url", "origin"],
                    capture_output=True, text=True)
            remote = (p.stdout or "").strip() if p.returncode == 0 else ""
        slug = repo_slug(remote)
        if slug is None:
            unread.append(row.get("project") or row.get("path"))
        else:
            slugs.add(slug)
            if paths is not None:
                paths[slug] = row["path"]
    return sorted(slugs), unread


def _pr_page(slug: str, cursor, run) -> dict:
    owner, name = slug.split("/", 1)
    cmd = ["gh", "api", "graphql", "-f", "query=" + PR_PAGE_QUERY,
           "-f", "owner=" + owner, "-f", "name=" + name,
           "-F", "limit=" + str(PR_LIMIT)]
    if cursor:
        cmd += ["-f", "cursor=" + cursor]
    p = run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "gh failed").strip()[:200])
    payload = json.loads(p.stdout or "{}")
    if payload.get("errors"):
        raise RuntimeError(str(payload["errors"])[:200])
    try:
        return payload["data"]["repository"]["pullRequests"]
    except (KeyError, TypeError):
        raise RuntimeError(f"{slug}: repository read failed") from None


def _flatten_pr(node: dict, slug: str) -> dict:
    pr = {k: node.get(k) for k in (
        "number", "url", "title", "headRefName", "isCrossRepository", "createdAt",
        "headRefOid", "mergeable", "isDraft", "autoMergeRequest")}
    pr["commits"] = [(n.get("commit") or {}) for n in
                     (node.get("commits") or {}).get("nodes") or []]
    pr["reviews"] = (node.get("reviews") or {}).get("nodes") or []
    rollup = []
    for entry in (node.get("statusCheckRollup") or {}).get("nodes") or []:
        contexts = ((entry.get("commit") or {}).get("statusCheckRollup") or {}).get("contexts") or {}
        rollup.extend(contexts.get("nodes") or [])
    for context in rollup:
        if context.get("__typename") == "CheckRun":
            workflow = (((context.get("checkSuite") or {}).get("workflowRun") or {})
                        .get("workflow") or {}).get("name")
            if workflow:
                context["workflowName"] = workflow
    pr["statusCheckRollup"] = rollup
    pr["repo"] = slug
    return pr


def fetch_prs(slug: str, run=subprocess.run) -> list:
    prs = []
    cursor = None
    for _ in range(PR_MAX_PAGES):
        page = _pr_page(slug, cursor, run)
        prs.extend(_flatten_pr(node, slug) for node in page.get("nodes") or [])
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            return prs
        cursor = info.get("endCursor")
    raise RuntimeError(f"{slug}: more than {PR_LIMIT * PR_MAX_PAGES} open PRs, "
                       "page may be truncated")


def label_ids(sync, team_id: str, names: list) -> list:
    nodes = ((((sync.graphql(TEAM_LABELS_QUERY, {"t": team_id}) or {}).get("team") or {})
              .get("labels") or {}).get("nodes") or [])
    by = {(n.get("name") or "").strip().lower(): n.get("id") for n in nodes}
    return [by[n] for n in names if by.get(n)]


def gap_ticket(sync, team_id: str, reason: str, g: dict, budget: dict, ids: dict) -> tuple:
    """(ticket identifier or "", what happened). Files at most budget['new'] tickets."""
    if g["builder"]:
        b = ((sync.graphql(BUILDER_QUERY, {"id": g["builder"]}) or {}).get("issue")) or {}
        if (b.get("state") or {}).get("type") in OPEN_TYPES:
            return b.get("identifier") or g["builder"], "builder"
        # The builder closed while the gap is still live: the sweep owns it now.
    nodes = (((sync.graphql(KEYED_QUERY, {"t": team_id, "k": f"kipi-key: {KEY_PREFIX}{reason} "})
               or {}).get("issues") or {}).get("nodes") or [])
    opened, canceled = pick_keyed(nodes)
    if opened:
        return opened["identifier"], "keyed"
    if canceled:
        return "", f"{DECLINED_PREFIX} {canceled['identifier']} was Canceled; respected, nothing filed"
    if budget["new"] <= 0:
        return "", f"not filed: {MAX_NEW_TICKETS} new tickets this run already"
    if ids.get("labels") is None:
        ids["labels"] = label_ids(sync, team_id, [OWNER_LABEL, TRIAGE_LABEL])
        proj = ((sync.graphql(PROJECT_QUERY, {"n": HOME_PROJECT}) or {}).get("projects") or {})
        ids["project"] = ((proj.get("nodes") or [{}])[0] or {}).get("id")
    if len(ids["labels"]) != 2:
        return "", f"not filed: team lacks {OWNER_LABEL} or {TRIAGE_LABEL}"
    try:
        payload = gap_issue_payload(reason, g, team_id, ids["labels"], ids["project"])
    except ValueError as exc:  # PlanTicketRefused: this function's own not-filed answer
        # PR #1093 round 1: uncaught, a refusal escaped the sweep's not-filed path.
        return "", f"not filed: {str(exc)[:200]}"
    res = sync.graphql(sync.ISSUE_CREATE, {"input": payload}) or {}
    node = (res.get("issueCreate") or {}).get("issue") or {}
    if not node.get("identifier"):
        return "", "not filed: issueCreate returned no issue"
    budget["new"] -= 1
    return node["identifier"], "filed"


def upsert_comment(sync, ticket: str, reason: str, g: dict, budget: dict) -> str:
    issue = ((sync.graphql(BUILDER_QUERY, {"id": ticket}) or {}).get("issue")) or {}
    comments = issue.get("comments") or {}
    found = marker_comment(comments.get("nodes") or [], reason)
    body = gap_comment(reason, g, ticket)
    if found and f"set={gap_digest(g)} -->" in (found.get("body") or ""):
        return "unchanged"
    if budget["comments"] <= 0:
        return "comment deferred: write cap"
    if found:
        res = sync.graphql(COMMENT_UPDATE, {"id": found["id"], "input": {"body": body}}) or {}
        ok = (res.get("commentUpdate") or {}).get("success")
    elif (comments.get("pageInfo") or {}).get("hasNextPage"):
        # 100+ comments and no marker on page one: it may be on page two. A second
        # marker comment is the duplicate this job promises never to write.
        return "comment skipped: marker may be past page one"
    else:
        res = sync.graphql(COMMENT_CREATE, {"input": {"issueId": issue["id"], "body": body}}) or {}
        ok = (res.get("commentCreate") or {}).get("success")
    budget["comments"] -= 1
    return "comment written" if ok else "comment refused"


def owner_repos(owners: set, known: set, run=subprocess.run) -> list:
    """Slugs under the fleet's GitHub owners with an open PR that no registry row names.

    claudemy #13 sat open from 2026-11-09 because no registry row names claudemy,
    so fleet_repos never listed it (ASK-6798 recon). A failed search raises: the run
    is then incomplete, never "no such repo"."""
    out = set()
    for owner in sorted(owners):
        p = run(["gh", "search", "prs", "--owner", owner, "--state", "open", "--limit",
                 str(SEARCH_LIMIT), "--json", "repository"], capture_output=True, text=True,
                timeout=120)  # a hung run never exits, and launchd-health sees only exits (sp-ed77623e)
        if p.returncode != 0:
            raise RuntimeError((p.stderr or "gh search failed").strip()[:200])
        rows = json.loads(p.stdout or "[]")
        if len(rows) >= SEARCH_LIMIT:
            raise RuntimeError(f"{owner}: {SEARCH_LIMIT}+ open PRs, the search may be truncated")
        out |= {(r.get("repository") or {}).get("nameWithOwner") or "" for r in rows}
    known_l = {k.lower() for k in known}
    return sorted(s for s in out - {""} if s.lower() not in known_l)


def redrive_picks(path: str, run=subprocess.run) -> dict:
    """{pr number: "action: reason"} from review-redrive.py select --all, asked, never copied."""
    p = run([sys.executable, str(HERE / "review-redrive.py"), "--repo-dir", path, "select", "--all"],
            capture_output=True, text=True, timeout=300)
    # cmd_select --all: rc 0 with one "action issue pr head reason" line per pick,
    # rc 1 for no candidate, rc 2 for gh unreadable.
    if p.returncode == 1:
        return {}
    if p.returncode != 0:
        raise RuntimeError(f"review-redrive.py rc {p.returncode}")
    out = {}
    for line in (p.stdout or "").splitlines():
        f = line.split("\t")
        if len(f) == 5 and f[2].isdigit():
            out[int(f[2])] = f"{f[0]}: {f[4]}"
    return out


def pr_fixers(prs: list, paths: dict, state_dir: str, incomplete: list, run=subprocess.run,
              unread=None) -> dict:
    """{key: text} naming the fixer that selects each PR. Selection is not a run, so a
    named fixer never stops the line; it only says which consumer failed to take it.
    Measured 2026-12-10: review-redrive selected #1059 and #1073 for two days while its
    only caller, kipi-dispatch.sh, exited on the api-keys pause every tick. `unread`
    gets each slug whose review-redrive probe failed, so its line does not say "none"."""
    out = {}
    unread = unread if unread is not None else set()
    try:
        ladder = importlib.util.spec_from_file_location("cap_ladder_for_stall_sweep", HERE / "cap-ladder.py")
        cap = importlib.util.module_from_spec(ladder)
        ladder.loader.exec_module(cap)
    except Exception as exc:
        incomplete.append(f"cap-ladder.py: {str(exc)[:160]}")
        cap = None
    for slug in sorted({p["repo"] for p in prs if p["repo"] in paths}):
        try:
            picks = redrive_picks(paths[slug], run=run)
        except Exception as exc:
            incomplete.append(f"review-redrive {slug}: {str(exc)[:160]}")
            unread.add(slug)
            continue
        for pr in prs:
            if pr["repo"] == slug and pr.get("number") in picks:
                out[pr_key(pr)] = f"review-redrive.py selects it ({picks[pr['number']][:120]})"
    for pr in prs:
        if cap is None or pr_key(pr) in out:
            continue
        try:
            why = cap.ladder_owns(pr["repo"], pr["number"], pr.get("headRefName") or "", state_dir,
                                  title=pr.get("title") or "")
        except Exception as exc:  # PR #1085 review, minor 6: one bad ledger row is one PR, not the run
            incomplete.append(f"cap-ladder {pr_key(pr)}: {str(exc)[:160]}")
            continue
        if why:
            out[pr_key(pr)] = f"cap-ladder.py owns it ({why[:120]})"
    return out


def pr_owners(sync, issues, state_dir: str) -> dict:
    """{ASK-N: text} for a lane marker or a live worker claim: the only owners.

    An unreadable lane marker owns too (PR #1085 review, major 1): lane_marker fails
    closed on it, and read as "no owner" one torn marker file hid a held PR from
    its owner."""
    out = {ident: f"lane: {text}" for ident, (_cls, text) in lane_classes(sync, issues).items()}
    for ident in issues:
        if ident not in out:
            claim = sync.live_claim(os.path.join(state_dir, "worktrees"), ident)
            if claim:
                out[ident] = f"live run: {claim}"
    return out


def file_pr_line(pr: dict, why: str, run=subprocess.run) -> tuple:
    """(Linear id or "", what happened). Through slack-notify.sh, the one alert path,
    which hands it to alert-to-linear.py. Exit 0 is not a record: only a line that
    names a ticket is (pr-owner.py filed_ticket)."""
    po = _load_pr_owner()
    notify = os.environ.get("KIPI_NOTIFY") or str(HERE / "slack-notify.sh")
    p = run(["bash", notify, pr_line_text(pr, why, po.alert_ref(pr_key(pr)))],
            capture_output=True, text=True, timeout=120)
    ident = po.filed_ticket(p.stdout or "") if p.returncode == 0 else ""
    if not ident:
        return "", f"line not filed ({' '.join((p.stderr or p.stdout or '').split())[-160:]})"
    return ident, f"line {ident}"


def is_review_stub(text: str) -> bool:
    return _HAS_VERDICT.search(text or "") is None


def _pid_alive(pid: int) -> bool:
    """True when the PID exists. Permission errors mean it exists; only ESRCH is dead."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _started_after(pid: int, marker: pathlib.Path) -> bool:
    """linear-claim.py's answer, or False: without it the marker stands."""
    try:
        spec = importlib.util.spec_from_file_location("claim_for_stall_sweep", HERE / "linear-claim.py")
        claim = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = claim
        spec.loader.exec_module(claim)
        return claim.started_after(pid, str(marker))
    except Exception:
        return False


def review_run_live(f: pathlib.Path, pid_alive=_pid_alive) -> bool:
    """True when a review's own .live marker names a process that still exists.

    The marker is written by run_engine before the engine starts and removed when
    it returns, so a live PID is the writer's proof, not an age inference. A marker
    left by a killed run names a dead PID and does not hide the stub. Nor does one whose
    number was given out again: that process started after the marker (ASK-7562).
    """
    marker = f.with_name(f.name + LIVE_SUFFIX)
    try:
        text = marker.read_text().strip()
        pid = int(text.splitlines()[0])
    except (OSError, ValueError, IndexError):
        return False
    return pid_alive(pid) and not _started_after(pid, marker)


def killed_review_stubs(dirs, now: datetime, pid_alive=_pid_alive) -> list:
    """Round-counted review files a killed run left with no verdict. Pure but for reads.

    Skipped: a file whose .live marker names a live review process (a supported
    KIPI_REVIEW_TIMEOUT can exceed STUB_MIN_AGE_HOURS), one under the age floor
    (its run may be live and have no marker yet), one past the window, and the file
    its PR's verdict record names (REVIEW_UNUSABLE keeps an unusable .md and records
    UNSTATED: that run finished and posted its status)."""
    out = []
    for d in dirs:
        d = pathlib.Path(d)
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for name in names:
            m = REVIEW_ROUND_NAME.match(name)
            if not m:
                continue
            f = d / name
            try:
                age_h = (now.timestamp() - f.stat().st_mtime) / 3600.0
                if not (STUB_MIN_AGE_HOURS <= age_h <= STUB_WINDOW_HOURS):
                    continue
                if review_run_live(f, pid_alive):
                    continue
                if not is_review_stub(f.read_text(errors="replace")):
                    continue
            except OSError:
                continue
            try:
                rec = json.loads((d / f"{m.group('key')}.verdict.json").read_text())
            except (OSError, ValueError):
                rec = {}
            if isinstance(rec, dict) and rec.get("review") and \
                    os.path.basename(str(rec["review"])) == name:
                continue
            out.append(f)
    return out


def stub_pr(f: pathlib.Path) -> tuple:
    """(owner/repo or "", pr number) from a review file name. artifact_key turned the
    slug's '/' into '_', so the first '_' is the split: GitHub owners hold none."""
    m = REVIEW_ROUND_NAME.match(f.name)
    slug = m.group("slug") or ""
    return (slug.replace("_", "/", 1) if slug else ""), int(m.group("pr"))


def stub_line_text(f: pathlib.Path, ref: str) -> str:
    slug, n = stub_pr(f)
    where = f"{slug} PR #{n}" if slug else f"PR #{n}"
    return (f"stall-sweep: {where} review produced no verdict: the review run was killed "
            f"before it wrote one, so no caller paged it. Stub {f.name} is kept as "
            f"{f.name}{NO_VERDICT_SUFFIX} and no longer counts as a round. Next step: "
            f"re-run its review (kipi review {n} --repo <its checkout> --post). ref {ref}")


def notify_line(text: str, run=subprocess.run) -> str:
    """The Linear id slack-notify.sh filed, or "" (pr-owner.py filed_ticket)."""
    notify = os.environ.get("KIPI_NOTIFY") or str(HERE / "slack-notify.sh")
    p = run(["bash", notify, text], capture_output=True, text=True, timeout=120)
    return _load_pr_owner().filed_ticket(p.stdout or "") if p.returncode == 0 else ""


def retire_review_stubs(stubs: list, notify) -> tuple:
    """(report, failed). Alert first, rename only on a filed line: a rename with no
    line would hide the stub from the next run, and the alert would be lost."""
    report, failed = [], []
    for f in stubs[:MAX_STUB_LINES]:
        slug, n = stub_pr(f)
        ref = _load_pr_owner().alert_ref(f"{slug}#{n}")
        ident = notify(stub_line_text(f, ref))
        if not ident:
            failed.append(f"{f.name}: line not filed; kept for the next run")
            continue
        try:
            os.replace(f, f.with_name(f.name + NO_VERDICT_SUFFIX))
        except OSError as exc:
            failed.append(f"{f.name}: line {ident} filed, rename failed ({exc})")
            continue
        report.append(f"{f.name}: line {ident}, renamed {NO_VERDICT_SUFFIX}")
    return report, failed


def apply_pr_lines(sync, d: dict, state: dict, now: datetime, run=subprocess.run) -> tuple:
    """(new state, report lines, failures). The only writer of PR_LINES_PATH's content."""
    state = dict(state)
    report, failed = [], []
    for key, why in d["clear"]:
        state.pop(key, None)
        report.append(f"clear {key}: {why}")
    for pr, why in d["file"][:MAX_PR_LINES]:
        ident, what = file_pr_line(pr, why, run=run)
        report.append(f"line {pr_key(pr)}: {what}")
        if not ident:
            failed.append(pr_key(pr))
            continue
        state[pr_key(pr)] = {"repo": pr["repo"], "pr": pr["number"], "issue": pr_issue(pr),
                             "line_at": now.isoformat(timespec="seconds"), "linear": ident}
    return state, report, failed


def write_json(path: pathlib.Path, payload: dict) -> None:
    """One writer (this script under --apply), atomic rename. last-run.json is audit
    only, no job reads it; refusals.json is read back by the next run of this script."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.stem}.", suffix=".json")
    with os.fdopen(fd, "w") as fh:
        json.dump(payload, fh, indent=2, sort_keys=True)
    os.replace(tmp, path)


def load_json(path: pathlib.Path) -> dict:
    """{} when missing, torn or not an object: the refusal clocks then start now."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def dispatch_checkout(slug: str, path: str) -> str:
    """The checkout kipi-dispatch.sh actually enters for this repo, when that is
    not its registry path.

    THE HOME REPO IS THE ONE THAT MOVES. kipi-dispatch-pinned.sh runs the skeleton
    from $HOME/.local/state/kipi/dispatch/<repo> so a human parked on a branch
    cannot stall the loop; every other repo is entered at its registry path. A
    registry-only .kipi-no-dispatch check therefore misses the pacer pause on the
    home repo: stall-sweep read the shared checkout, found no switch, and called
    its PRs stuck while the dispatcher was off by decision (ASK-7374).

    Only an existing pinned checkout counts. A missing one is not evidence of a
    pause, and the registry path remains the answer.
    """
    pinned = pathlib.Path.home() / ".local" / "state" / "kipi" / "dispatch" / slug.split("/")[-1]
    return str(pinned) if (pinned / ".git").exists() else path


def outside_repos(slugs: list, paths: dict, incomplete: list) -> tuple:
    """({slug: open PRs} for owner repos no registry row names, {slug: why excluded}).

    Excluded, and only these (ASK-6798): a registry repo behind its no-dispatch kill
    switch (pr-owner.py honours the same file), and a repo the founder's archive hook
    denies. A failed read is listed as incomplete, never read as an empty repo.

    THE SWITCH IS READ WHERE THE DISPATCHER READS IT (ASK-7374). For the home repo
    that is the pinned checkout, not the registry's shared one; checking only the
    latter left a pacer-paused repo's PRs looking stuck and sent a false line."""
    excluded = {}
    for s in slugs:
        registered = paths.get(s, "/nonexistent")
        pinned = dispatch_checkout(s, registered)
        if (pathlib.Path(registered) / NO_DISPATCH_FILE).exists():
            excluded[s] = f"registry repo marked no-dispatch ({NO_DISPATCH_FILE})"
        elif pinned != registered and (pathlib.Path(pinned) / NO_DISPATCH_FILE).exists():
            excluded[s] = f"dispatch checkout marked no-dispatch ({NO_DISPATCH_FILE}: {pinned})"
    extra = {}
    try:
        others = owner_repos({s.split("/")[0] for s in slugs}, set(slugs))
    except Exception as exc:
        incomplete.append(f"owner repo search: {str(exc)[:160]}")
        return extra, excluded
    for slug in others:
        if archived(slug, slug.split("/")[-1]):
            excluded[slug] = "the archived engagement (ps-archive-deny.sh)"
            continue
        try:
            extra[slug] = fetch_prs(slug)
        except Exception as exc:
            incomplete.append(f"PRs {slug}: {str(exc)[:160]}")
    return extra, excluded


def stuck_prs(sync, seen: dict, state_dir: str, now: datetime, apply: bool, incomplete: list,
              movers: dict = None) -> dict:
    """Read the stuck-PR state, decide, and under --apply act and write it back.

    seen: prs (registry repos), extra {slug: prs}, excluded {slug: why}, paths
    {slug: local path}, read (slugs whose PR list was read this run)."""
    excluded = seen["excluded"]
    population = [p for p in seen["prs"] if p["repo"] not in excluded]
    population += [p for prs in seen["extra"].values() for p in prs]
    state_path = PR_LINES_PATH or (pathlib.Path.home() / ".local" / "state" / "kipi" /
                                   "stall-sweep" / "pr-lines.json")
    state = load_json(state_path)
    idle =[p for p in population if pr_key(p) not in state
            and (idle_hours(pr_last_activity(p), now) or 0) >= IDLE_HOURS]
    issues = sorted({pr_issue(p) for p in population if pr_key(p) in state or p in idle} - {None})
    try:
        owners = pr_owners(sync, issues, state_dir)
    except Exception as exc:
        # Unread owners are not "no owner": nothing is filed on a guess.
        incomplete.append(f"stuck PRs: owners unread ({str(exc)[:140]})")
        return {"file": [], "clear": [], "report": [], "failed": [],
                "excluded": excluded, "state": str(state_path)}
    unread = set()
    fixer_prs = sorted({pr_key(pr) for pr in idle})
    ctx = {"owners": owners, "repos_read": seen["read"], "reviews": REVIEWS_DIR,
           "excluded": excluded, "fixers_unread": unread,
           "fixers": pr_fixers(idle, seen["paths"], state_dir, incomplete, unread=unread)}
    if movers is not None:
        movers.update({"owners": owners, "owner_issues": issues,
                       "fixers": ctx["fixers"], "fixer_prs": fixer_prs})
    d = plan_pr_lines(population, state, ctx, now)
    report, failed = [], []
    if apply:
        new_state, report, failed = apply_pr_lines(sync, d, state, now)
        write_json(state_path, new_state)
    return {"file": [f"{pr_key(pr)}: {why}" for pr, why in d["file"]],
            "clear": [f"{k}: {why}" for k, why in d["clear"]],
            "keep": [f"{k}: {why}" for k, why in d["keep"]],
            "owned": [f"{k}: {why}" for k, why in d["owned"]],
            "report": report, "failed": failed, "excluded": excluded, "state": str(state_path)}


def print_stuck(stuck: dict) -> None:
    print(f"  STUCK PRs: {len(stuck['file'])} to line, {len(stuck['clear'])} cleared, "
          f"{len(stuck.get('keep') or [])} waiting; state {stuck['state']}")
    for kind in ("file", "clear", "keep", "owned"):
        for line in stuck.get(kind) or []:
            print(f"    {kind.upper()} {line[:300]}")
    for slug, why in sorted(stuck["excluded"].items()):
        print(f"    EXCLUDED {slug}: {why}")
    for line in stuck["report"]:
        print(f"    DID {line[:300]}")


def print_overdue(rows: list) -> None:
    counts = {}
    for row in rows:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
    summary = " ".join(f"{kind}={counts[kind]}" for kind in sorted(counts))
    print(f"  OVER 72H: {len(rows)} tickets; {summary}".rstrip())
    for row in rows:
        line = f"    {row['issue'] or '-'} {row['hours']}h [{row['kind']}] {row['next']} | {', '.join(row['prs'])}"
        print(line[:300])


def main(argv: list) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--team", default=os.environ.get("KIPI_LINEAR_TEAM", "ASK"))
    ap.add_argument("--registry", default=None, help="instance-registry.json (default: the skeleton's)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--apply", action="store_true", help="write (default: report only)")
    try:
        args = ap.parse_args(argv)
    except SystemExit:
        return EXIT_USAGE
    if args.apply and os.environ.get("PYTEST_CURRENT_TEST"):
        print("stall-sweep: REFUSED --apply under pytest.", file=sys.stderr)
        return EXIT_REFUSED_FIXTURE

    reg_path = args.registry or linear_registry.default_registry_path()
    overlay = os.environ.get("KIPI_DISPATCH_TARGETS") or str(
        pathlib.Path.home() / ".config" / "kipi" / "dispatch-targets.json")
    facts = linear_registry.registry_facts(reg_path, overlay_path=overlay)
    try:
        hold = json.loads((QDIR / REGISTRY_REL).read_text())["labels"]
        with open(reg_path) as fh:
            reg = json.load(fh)
        fleet = board_projects(reg, facts)
    except (OSError, ValueError, KeyError) as exc:
        print(f"stall-sweep: a registry is unreadable ({exc}); nothing classified. Exit 9.",
              file=sys.stderr)
        return EXIT_INCOMPLETE
    if not facts["ok"]:
        print("stall-sweep: instance-registry.json unreadable; nothing classified. Exit 9.",
              file=sys.stderr)
        return EXIT_INCOMPLETE

    sync = _load_sync()
    try:
        sync.linear_api_key()
    except Exception as exc:
        print(f"stall-sweep: no Linear key configured ({exc})", file=sys.stderr)
        return EXIT_NO_KEY
    incomplete = []
    try:
        tickets, team_id = fetch_board(sync, args.team)
    except Exception as exc:
        print(f"stall-sweep: board walk failed ({exc}); nothing written. Exit 9.", file=sys.stderr)
        return EXIT_INCOMPLETE

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=IDLE_HOURS)
    idle = [t for t in tickets if (_ts(t.get("updatedAt")) or now) <= cutoff]
    state_dir = os.environ.get("KIPI_STATE_DIR") or str(pathlib.Path.home() / ".config" / "kipi")
    try:
        alert_refusal = _load_alert_triage().promotion_refusal
    except Exception as exc:
        incomplete.append(f"linear-alert-triage.py: {str(exc)[:160]}")
        alert_refusal = None
    local = linear_registry.local_by_project(facts)
    # Both readers of the archive hook sit under one handler (PR #689 review, minor 4):
    # with no idle ticket in a project, fleet_repos is the only one that asks it.
    try:
        arch = {p for p in {project_of(t) for t in idle} - {None}
                if archived((local.get(p) or {}).get("path") or p, p)}
        paths = {}
        slugs, unlisted = fleet_repos(facts, is_archived=archived, paths=paths)
        extra, excluded = outside_repos(slugs, paths, incomplete)
    except ArchiveGuardMissing as exc:
        print(f"stall-sweep: REFUSED, {exc}; the archived engagement cannot be told apart, "
              f"so nothing is read. Exit 9.", file=sys.stderr)
        return EXIT_INCOMPLETE
    projects = {project_of(t) for t in idle} - {None, facts["skeleton_project"]} - arch
    refusal = reachability(facts, projects & fleet)
    refusal_state, refused_hours = track_refusals(load_json(REFUSALS_PATH), refusal, now)

    try:
        owned = pr_owner_set()
    except Exception as exc:
        incomplete.append(f"pr-owner.py set: {str(exc)[:160]}")
        owned = None
    prs, read = [], set(extra)
    for slug in slugs:
        try:
            prs += fetch_prs(slug)
            read.add(slug)
        except Exception as exc:
            incomplete.append(f"PRs {slug}: {str(exc)[:160]}")

    all_prs = prs + [pr for rows in extra.values() for pr in rows]
    starts_path = pathlib.Path(state_dir) / "first-starts.json"
    worker_log = pathlib.Path(state_dir) / "linear-worker.log"
    saved_starts = load_json(starts_path)
    try:
        starts = first_starts(worker_log, saved_starts, tickets, all_prs)
    except Exception as exc:
        # Keep the sources that do not need the log; an unreadable log is not a
        # reason to forget a saved first start (or to write an empty one back).
        incomplete.append(f"first starts: {str(exc)[:160]}")
        try:
            starts = first_starts(os.devnull, saved_starts, tickets, all_prs)
        except Exception:
            starts = saved_starts

    def past_first_start(stamp):
        start = _ts(stamp)
        return start is not None and (now - start).total_seconds() > OVERDUE_HOURS * 3600

    overdue_ids = {ident for ident, stamp in starts.items() if past_first_start(stamp)}
    watch = {t.get("identifier"): t for t in idle}
    for ticket in tickets:
        ident = ticket.get("identifier")
        if ident in overdue_ids:
            watch[ident] = ticket
    watch = list(watch.values())
    try:
        started = started_classes(sync, watch, state_dir)
    except Exception as exc:
        incomplete.append(f"started tickets: {str(exc)[:160]}")
        started = {}
    unread_started = sorted(k for k, (cls, _) in started.items() if cls == "unread")
    if unread_started:
        incomplete.append(f"started tickets not read ({len(unread_started)}), skipped: "
                          + ", ".join(unread_started[:20]))
    try:
        lanes = lane_classes(sync, [t.get("identifier") or "" for t in watch])
    except Exception as exc:
        incomplete.append(f"lane markers: {str(exc)[:160]}")
        lanes = {}

    ctx = {"rows": hold, "fleet": fleet, "home": facts["skeleton_project"] or HOME_PROJECT,
           "refusal": refusal, "refused_hours": refused_hours, "started": started,
           "lanes": lanes, "alert_refusal": alert_refusal, "archived": arch, "pr_owned": owned}
    p = plan(tickets, prs, ctx, now)
    movers = {}
    try:
        stuck = stuck_prs(sync, {"prs": prs, "extra": extra, "excluded": excluded, "paths": paths,
                                 "read": read}, state_dir, now, args.apply, incomplete, movers)
    except Exception as exc:  # PR #1085 review, minor 6: the ticket half still runs
        incomplete.append(f"stuck PRs: {type(exc).__name__}: {str(exc)[:140]}")
        stuck = {"file": [], "clear": [], "report": [], "failed": [],
                 "excluded": excluded, "state": "unread"}

    pr_ids = {pr_issue(pr) for pr in all_prs if pr_issue(pr)}
    ticket_ids = {t.get("identifier") for t in tickets if t.get("identifier")}
    overdue_ticket_ids = (ticket_ids | pr_ids) & overdue_ids
    overdue_prs = [pr for pr in all_prs if pr_issue(pr) in overdue_ticket_ids]
    overdue_prs += [pr for pr in all_prs
                    if not pr_issue(pr) and past_first_start(pr.get("createdAt"))]
    owners = dict(movers.get("owners") or {})
    missing_owners = overdue_ticket_ids - set(movers.get("owner_issues") or ())
    if missing_owners:
        try:
            owners.update(pr_owners(sync, sorted(missing_owners), state_dir))
        except Exception as exc:
            incomplete.append(f"overdue owners: {str(exc)[:160]}")
    unread = set()
    known_fixer_prs = set(movers.get("fixer_prs") or ())
    missing_prs = [pr for pr in overdue_prs if pr_key(pr) not in known_fixer_prs]
    fixers = dict(movers.get("fixers") or {})
    if missing_prs:
        try:
            fixers.update(pr_fixers(missing_prs, paths, state_dir, incomplete, unread=unread))
        except Exception as exc:
            incomplete.append(f"overdue fixers: {str(exc)[:160]}")
    overdue_ctx = dict(ctx)
    overdue_ctx.update({"owners": owners, "fixers": fixers, "reviews": REVIEWS_DIR,
                        "fixers_unread": unread, "pr_owned": owned})
    try:
        overdue_rows = overdue(tickets, all_prs, starts, overdue_ctx, now)
    except Exception as exc:
        incomplete.append(f"overdue: {type(exc).__name__}: {str(exc)[:140]}")
        overdue_rows = []

    stubs = killed_review_stubs([REVIEWS_DIR, REVIEWS_DIR / "codex"], now)
    stub_report, stub_failed = ([], [])
    if args.apply and stubs:
        stub_report, stub_failed = retire_review_stubs(stubs, notify_line)

    handed, unhanded, declined = {}, {}, {}
    if args.apply and p["gaps"]:
        handed, unhanded, declined = hand_gaps(sync, team_id, p["gaps"])

    result = {"ts": now.isoformat(timespec="seconds"), "applied": bool(args.apply),
              "status": p["status"], "tickets_read": len(tickets), "prs_read": len(prs),
              "fresh": p["fresh"], "skipped": p["skipped"], "named": p["named"],
              "gaps": p["gaps"], "handed": handed, "unhanded": unhanded, "declined": declined,
              "repos_unlisted": unlisted, "refusals": refusal_state, "incomplete": incomplete,
              "stuck_prs": stuck, "overdue": overdue_rows,
              "review_stubs": {"found": [str(f) for f in stubs], "report": stub_report,
                               "failed": stub_failed}}
    if args.apply:
        overdue_state = {"ts": now.isoformat(timespec="seconds"),
                         "overdue": {row["issue"]: row["hours"] for row in overdue_rows
                                     if row["kind"] not in ("founder-held", "outside")}}
        writes = ((REFUSALS_PATH, refusal_state), (EVIDENCE_PATH, result),
                  (pathlib.Path(state_dir) / "first-starts.json", starts),
                  (pathlib.Path(state_dir) / "stall-overdue.json", overdue_state))
        for path, payload in writes:
            try:
                write_json(path, payload)
            except OSError as exc:
                print(f"stall-sweep: {path.name} not written ({exc})", file=sys.stderr)
    rc = verdict(args.apply, incomplete, unhanded, stuck["failed"] + stub_failed, p["gaps"])
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"stall-sweep: {headline(rc)}. {len(p['named'])} idle item(s) name a "
              f"consumer; {sum(len(g['items']) for g in p['gaps'].values())} in "
              f"{len(p['gaps'])} gap(s); {p['skipped']} outside scope.")
        for reason, g in sorted(p["gaps"].items()):
            where = handed.get(reason) or unhanded.get(reason) or declined.get(reason) or (
                f"builder {g['builder']}" if g["builder"] else "no ticket yet (report only)")
            print(f"  GAP {reason}: {len(g['items'])} -> {where}")
        print_stuck(stuck)
        print_overdue(overdue_rows)
        for f in stubs:
            print(f"  REVIEW-STUB {f.name}: killed review, no verdict"
                  f"{'' if args.apply else ' (dry run: not filed, not renamed)'}")
        for line in stub_report + stub_failed:
            print(f"  REVIEW-STUB {line}")
        for line in incomplete:
            print(f"  INCOMPLETE {line}")
    return rc


def headline(rc: int) -> str:
    """The header word, from the exit code (PR #1181 review, minor 1): the plan's own
    status said RED for a run whose every gap was handed or declined, and exited 0."""
    return {EXIT_OK: "GREEN", EXIT_RED: "RED"}.get(rc, "INCOMPLETE")


def hand_gaps(sync, team_id: str, gaps: dict) -> tuple:
    """(handed, unhanded, declined), each reason -> what happened.

    A gap whose keyed ticket was Canceled is DECLINED, not unhanded (ASK-6332): the
    Cancel is a recorded decision the sweep respects. It sat in unhanded, and an
    applied run with anything unhanded is red, so one respected Cancel (ASK-4138)
    kept the hourly job red on every run with nothing left to do."""
    handed, unhanded, declined = {}, {}, {}
    budget = {"new": MAX_NEW_TICKETS, "comments": MAX_COMMENT_WRITES}
    ids = {}
    for reason, g in sorted(gaps.items()):
        try:
            ticket, how = gap_ticket(sync, team_id, reason, g, budget, ids)
            if not ticket:
                (declined if how.startswith(DECLINED_PREFIX) else unhanded)[reason] = how
                continue
            handed[reason] = f"{ticket} ({how}); " + upsert_comment(sync, ticket, reason, g, budget)
        except Exception as exc:
            # One refused write must not abandon the other gaps.
            unhanded[reason] = f"write failed: {str(exc)[:160]}"
    return handed, unhanded, declined


def verdict(applied: bool, incomplete: list, unhanded: dict, stuck_failed: list, gaps: dict) -> int:
    """The run's exit code. A declined gap is absent from unhanded, so it is never red."""
    if incomplete:
        return EXIT_INCOMPLETE
    if applied and (unhanded or stuck_failed):
        return EXIT_RED
    if not applied and any(not g["builder"] for g in gaps.values()):
        return EXIT_RED
    return EXIT_OK



def _exec_ticket_gate():
    """exec_ticket_gate.py beside this file: the one owner of RULE-2026-12-11-EXECTICKET
    (ASK-6861). Every Linear create path runs it; test_exec_ticket_gate.py fails CI
    on a create path that does not."""
    import importlib.util as _ilu
    import os as _os
    spec = _ilu.spec_from_file_location(
        "exec_ticket_gate", _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                          "exec_ticket_gate.py"))
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
