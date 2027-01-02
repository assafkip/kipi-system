#!/usr/bin/env python3
"""Draft a Definition of Ready onto Linear issues that lack one. Bounded, nightly.

WHY THIS IS THE GATE ON AUTONOMY

The autonomous worker (see q-system/output/plans/linear-autonomous-design-2026-07-26.md)
only picks up issues that satisfy the SDLC standard's Definition of Ready. That is
not bureaucracy, it is the line between "agents get things done in the background"
and "agents produce plausible garbage in the background". Measured 2026-07-26:
125 of 146 issues on the ASK board had no DoR, including all 48 in cole-GTM. Until
that is fixed the worker has almost nothing it can safely touch.

WHY A NIGHTLY DRIP AND NOT ONE BIG PASS

125 issues of LLM judgment in one run is a long unattended session with no
checkpoint, and `claude -p` runs on the founder's SUBSCRIPTION, so it competes with
interactive work. `--limit` keeps each night small and resumable; the backlog
drains over days without a babysitter. That is the same reasoning behind the
open-loops heartbeat's per-instance timeout.

WHY IT APPENDS AND NEVER OVERWRITES

The issue description is the founder's own words. This adds a `## Definition of
Ready` section beneath it and touches nothing else. An LLM rewriting a human's
issue text is not a trade worth making, and Linear issues cannot be deleted here.

THE ONE EXCEPTION: REDRAFT (needs-scope-redrive, 2026-08-01)

There is a second selection mode. `linear-worker.sh` refuses an issue whose DoR
is unexecutable, labels it `needs-scope`, and tells the operator in writing that
"linear-dor-drafter.py re-scopes this ... no action is needed from the founder."
That was FALSE for as long as it had been printed: needs_dor() returned False on
any description containing "Definition of Ready", and a needs-scope issue HAS a
DoR -- having a bad one is exactly why it was refused. So every refusal was
parked permanently behind a message promising the opposite (ASK-148).

A redraft therefore DOES overwrite, but only the `## Definition of Ready` section
and never a byte above it: that section is this job's own prior output, not the
founder's words, so the append-only rule is not in tension with rewriting it.
The bounded-loop rules apply (REDRAFT_CAP, TERMINAL_NOTE) because a redraft loop
that keeps producing unexecutable specs would cycle an issue between the worker
and this job forever.

AUDHD: every drafted DoR carries an Energy mode and a Time Est, per
`.claude/rules/audhd-interaction.md` — an issue the founder cannot pick up by
energy level is not actually ready for a human either.

Exit 0 always: this runs from launchd and must not mark its own job failed.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# Background `claude -p` goes through the lean-call contract (empty cwd, no
# settings, no tools unless declared). RCA 2026-10-06 root cause #3.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lean_call  # noqa: E402
# Billed to a fleet API key through the one metered door (ASK-4311).
import fleet_door  # noqa: E402
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ORDER_PROJECT = "kipi-system"  # the one repository on the road (linear-worker.sh road_mode)
ORDER_REPO = HERE.parents[2]
QROOT = HERE.parent.parent
STATE = Path.home() / ".config" / "kipi" / "linear-dor-state.json"
DOR_HEADING = "## Definition of Ready"
TEAM_KEY = "ASK"

# Where this job's own failures go. Exit 0 keeps launchd calm, which also means
# launchd-health-check.py (it keys on a non-zero LastExitStatus) never sees a bad
# night here. So the run reports itself instead. ONE permanent issue, deduped by
# the kipi-key marker exactly like fleet-health-daily.py, with a comment per
# failing run -- a new issue every night would be its own kind of silence.
FAILURE_REPO = "kipi-system"
FAILURE_KEY = "linear-dor/run-failure"
FAILURE_TITLE = "linear-dor: nightly DoR drafter reported failures"

# ONE definition, used by the writer (the create payload) and by the selector
# (needs_dor). The job's own failure record has no explicit state, so it lands in
# `backlog` and passed the job's own selector -- tomorrow night it would spend one
# of the plist's bounded `claude -p` slots writing LLM prose onto the operator's
# failure log. Matched narrowly on THIS job's key rather than on any kipi-key
# marker: other machine-filed issues (fleet-health-daily's findings) are real work
# items and a DoR helps them. (PR #12 round-2 review, nit.)
FAILURE_MARKER = f"<!-- kipi-key: {FAILURE_KEY} -->"

# The marker alert-to-linear.py stamps into every ticket it files. Matched on the
# marker rather than the title prefix or the owner label: the prefix is prose a
# human can edit and the label is shared with every other Sana issue, while this
# is the writer's own machine-readable claim about what the ticket IS.
#
# MATCHED IN THE WRITER'S STRUCTURAL FORM, NOT AS A BARE NAME (ASK-839, PR #191
# review round 4). alert-to-linear.py:515 emits
# `<!-- kipi-alert-fingerprint: <fp> -->`; testing for the bare name matched any
# issue whose body merely DISCUSSES the alert mechanism, and dropped it from
# drafting forever with no counter and no line of output. ASK-839 itself is that
# issue -- its own description says the tickets "carry `kipi-alert-fingerprint`",
# so the issue that built this exclusion was excluded by it. Same class as the
# bare "Definition of Ready" substring that removed a founder's issue from this
# drafter (sp-b784a19a): a comment marker is structure, a sentence naming it is
# not.
ALERT_FINGERPRINT_MARKER = "kipi-alert-fingerprint"
ALERT_FINGERPRINT_RE = re.compile(r"<!--\s*" + re.escape(ALERT_FINGERPRINT_MARKER)
                                  + r"\s*:")


def is_alert_ticket(description: str) -> bool:
    """ONE definition of "alert-to-linear.py filed this", used by the selector and
    by the reporting count. Two substring tests in two places is how they drift."""
    return bool(ALERT_FINGERPRINT_RE.search(description or ""))

# K9 (ASK-4410, PR #734 review major 2): a SPILLOVER ticket is the one alert shape
# that is dispatch work once it has a DoR (RULE-2026-11-09-B part 3), so this job
# drafts onto it. The form is what spillover-linear-check.py message_for writes;
# linear-worker.sh is_fleet_alert holds the same text and test_spillover_dispatch.py
# pins all three together. Without a writer the worker exemption fired on nothing.
SPILLOVER_FORM = " | resolve with prd_runner spillover resolve "


def is_spillover_ticket(description: str) -> bool:
    return is_alert_ticket(description) and SPILLOVER_FORM in (description or "")

# The single founder-ping channel (.claude/rules/founder-notifications.md).
# Used ONLY when the report itself could not reach the board -- an open Linear
# issue is the signal on a normal failing night, and a nightly Slack line on top
# of it would train the founder to ignore the channel.
NOTIFY_SCRIPT = HERE / "slack-notify.sh"

# A closed permanent issue must be REOPENED, never quietly commented on. The
# dedup key outlives the issue's state and fetch_remote_state cannot see state
# (its query filters on project and does not select it), so the first time the
# operator did the right thing -- fix the cause, close the issue -- every later
# failing night became a comment on a Done issue with nothing open on the board.
# The detector switched itself off at exactly the moment it was working.
# (PR #12 review, major 1.)
CLOSED_STATE_TYPES = ("completed", "canceled")
REOPEN_TARGET_TYPES = ("unstarted", "backlog")  # prefer Todo, settle for Backlog

# Failures a run could not file (Linear down at 03:00 is the routine unattended
# case) are held in the state file and flushed by the next run. Before this the
# list was dropped to stderr and the state file had no reader anywhere in the
# repo -- a write-only artifact is not a record. (PR #12 review, major 2.)
PENDING_CAP = 50

# Linear can also be down BEFORE anything is attempted (the team lookup at the
# top of main()). That path used to return immediately: no state write, so ran_at
# froze and the file could not serve as a freshness deadman, the held backlog
# silently stopped draining, and launchd saw exit 0. Now the night still leaves a
# heartbeat, and the founder gets ONE ping per outage rather than one per night --
# a nightly line for the whole duration of an outage is how a channel becomes one
# nobody reads (founder-notifications.md: unchanged status is noise, not a ping).
# Edge-triggered off this verdict: any successful run overwrites it, so the next
# outage is a new event and pings again. (PR #12 round-2 review, minor.)
START_UNREACHABLE = "unreachable-at-start"

# ...but edge-triggered alone buys UNBOUNDED silence: miss the one ping and a
# three-week outage is three weeks of nothing. launchd-health-check.py solves the
# same problem with FAIL_PING_TTL_SECONDS = 6h. This job now runs every 2 hours,
# so the bound is counted in runs, not nights: run 1, then every 84th (12 runs a
# day for 7 days). Once a week says "still dark" without training the founder to
# swipe the channel away.
START_UNREACHABLE_REPING_NIGHTS = 7
START_UNREACHABLE_REPING_INTERVALS = START_UNREACHABLE_REPING_NIGHTS * 12

# Linear does NOT answer {"issue": null} for an id it does not have. It answers
# HTTP 200 with an `errors` array, and linear-sync.graphql raises on any errors
# array (linear-sync.py:381). Captured live 2026-07-27 against both a well-formed
# uuid with nothing behind it and a non-uuid string -- identical payload:
#   [{"message": "Entity not found: Issue", ..., "code": "INPUT_ERROR",
#     "statusCode": 400, "userError": true, ...}]
# So "this issue is gone" arrives as an exception indistinguishable from "Linear
# is down" unless something reads the message. Untreated, the operator deleting
# the bot-filed issue meant nothing was ever filed again plus a nightly false
# "Linear unreachable" ping while Linear was fine. (PR #12 round-2 review, major.)
#
# Matched on the message and deliberately NOT on INPUT_ERROR alone: a malformed
# query is also INPUT_ERROR, and reading that as "gone" would fork a new permanent
# issue every night. Linear issues cannot be deleted here (destructive-op-deny.sh
# blocks *delete* and archive), so an over-match is unrecoverable while an
# under-match only holds the failures for the next run.
MISSING_ISSUE_MARKER = "entity not found"

# Escape hatch for a claude installed somewhere CLAUDE_FALLBACKS never heard of
# (nvm, volta, asdf all put it under a versioned dir). A hardcoded list cannot be
# exhaustive; this makes it not the last word.
CLAUDE_BIN_ENV = "KIPI_CLAUDE_BIN"

# Where `claude` lives when PATH does not say. The plist runs `/bin/bash -lc`,
# and `-l` sources BASH login files -- the founder's shell is zsh, so the PATH
# entry for ~/.local/bin never loads under launchd. Interactively it works
# because PATH is inherited from the parent shell, which is why this was invisible
# until the job was actually kickstarted (2026-07-27: 8 of 8 drafts died on
# FileNotFoundError while launchd recorded LastExitStatus=0). Resolving the binary
# here rather than trusting the scheduler's environment fixes it for every caller.
CLAUDE_FALLBACKS = (
    Path.home() / ".local" / "bin" / "claude",
    Path.home() / ".claude" / "local" / "claude",
    Path("/opt/homebrew/bin/claude"),
    Path("/usr/local/bin/claude"),
)

# Statuses worth drafting for. A Done/Canceled issue needs no DoR, and drafting
# onto one would be pure noise on a permanent object.
DRAFTABLE_STATE_TYPES = ("backlog", "unstarted")
# PLUS a started issue nobody is working (ASK-3825, RULE-2026-11-06-B). A run that
# failed or parked left its ticket In Progress and this job read Backlog only, so
# a needs-scope refusal on a started ticket was never redrafted. Which started
# issue counts is linear-sync.py started_hold_reason, the SAME rule the worker
# picker uses, decided once per run in fetch_draftable and passed in as
# `started_ok`; selection_mode stays pure and reads no network.

# The worker's refusal label. This is the redrive input: the issue is selected
# BECAUSE it carries this, not excluded because it already has a DoR.
NEEDS_SCOPE_LABEL = "needs-scope"

# How many times this job may rewrite one issue's DoR before it stops.
# Three, matching self-healing-retry.md's attempt cap: the same reasoning applies
# (a fourth identical-quality attempt is not new information, it is a slot spent).
REDRAFT_CAP = 3

# The redraft counter lives in the ISSUE DESCRIPTION, not in the state file and
# not in attempts-ledger.py.
#   - not the ledger: out of scope by founder deferral (sp-626e9452), and a  # spillover-skip
#     read-then-write from a second process is the race that file exists to stop.
#   - not ~/.config/kipi/linear-dor-state.json: that is one machine's scratch. A
#     cap whose count evaporates on a new laptop is not a cap, and the terminal
#     rationale has to be READABLE on the issue by whoever opens it anyway. If
#     the rationale must live on the issue, so must the number behind it.
# Single writer: this job is the only thing that writes this marker, and it
# writes it only inside apply_write(), which is the one path to a description write.
REDRAFT_MARKER_RE = re.compile(r"<!--\s*kipi-dor:\s*redrafts=(\d+)(\s+terminal)?(?:\s+unwritten=(\d+): (.+?))?\s*-->")

# What goes on the issue when the cap is spent. Deliberately NOT a new escalation
# tier -- the PRD rejects manufactured tiers (codex finding 5). It is an honest
# terminal for this job only: cap-ladder.py takes the ticket and buys one draft per rung (ASK-3829).
TERMINAL_NOTE = f"""> **Redraft cap reached ({REDRAFT_CAP} of {REDRAFT_CAP}). This is an honest terminal, not a queue.**
>
> `linear-dor-drafter.py` tried to rewrite this Definition of Ready {REDRAFT_CAP} times and got
> no version that passed both its own check and the autonomous worker. This job makes no further
> move here: a {REDRAFT_CAP + 1}th rewrite would produce a spec of the same quality and
> spend another night's slot. The `needs-scope` label stays ON deliberately, so the
> picker keeps this out of the loop instead of cycling it.
>
> What is missing is a scope decision: what bounded outcome this issue is actually
> asking for. That is a real dead end for this job, recorded here rather than left
> looking like pending work.
>
> `cap-ladder.py` (com.kipi.cap-ladder, every 2 h) takes this ticket as a cap when it has no open
> PR. Each rung gives the drafter one more draft; its last rung ends the ticket."""

# THE FILES BULLET IS A MACHINE INPUT, NOT PROSE (ASK-7125). kipi-dispatch.sh asks
# parallel_eligibility.py whether a second lane may start, and that module's whole
# input is this one line: every space/comma/backtick word has to read as a
# repo-relative path or glob, or the ticket runs alone. One wording, shared by the
# first draft and the redraft, so the two cannot drift apart. files_line_problem()
# is the enforcement half -- a prompt alone is not enforcement in this repo.
FILES_RULE = """the explicit paths you'd expect to touch, comma-separated on ONE
  line, each REPO-RELATIVE (`q-system/.q-system/scripts/foo.py`, never `~/x`, never
  `/Users/...`, never a bare URL). Nothing else on that line: no prose, no "and its
  tests", no parentheses. Every test file by its path, never a folder that holds folders.
  If the paths are genuinely unknown, write exactly
  "unknown - needs a recon pass" rather than inventing them."""

# ONE wording for the draft and the redraft, so the two cannot drift apart.
# The number is PR_MAX_LINES in change-size.py, held by test_small_change_rule.py
# (ASK-4617).
SIZE_RULE = """The whole change fits in one PR under 300 changed lines, tests counted. If
  the issue needs more, keep the whole ticket's outcome here, name the paths of all parts in
  Files, and add the one bullet allowed beyond the five, after "Not doing": `- **Parts:**`, with one line per part in
  build order, at least two, each working alone with its tests, exactly like this:
  `- [ ] Part 1: <outcome; its files; its check>`. A line already [x] has merged: keep it word
  for word, and number new parts on after it. A part is named there, never under "Not doing". If the issue is a fault, cover the
  same fault everywhere it occurs, not only the place named."""

CHECK_RULE = """one test command in backticks, red today and green after, for example
  `python3 -m pytest -q path/to/test_x.py`. The test may be new: name it here and in Files.
  No test when every file in Files is how a page looks or what it says, data or notes (.html
  without a change to its script, .css, pictures, texts outside plugins/ and q-system/.q-system/):
  then write exactly: it opens, no test. And name no test file."""

MAY_NARROW = "Without parts, narrowing the outcome is correct and expected; do not preserve ambition you cannot bound."
NEEDS_PARTS = """This ticket is too big for one PR, so ONE change is not enough here: the Parts bullet is required, with
at least two part lines, landed ones counted, one or more still `- [ ]`. An answer without it is refused, a narrower one too."""

PROMPT = """You are writing a Definition of Ready for one Linear issue in a software fleet.

Repo/project: {project}
Title: {title}

Existing description:
---
{description}
---

{route}

Write ONLY the body of a "Definition of Ready" section. No preamble, no heading, no
code fences. Use exactly these five bullets, in this order:

- **Outcome:** one sentence, what is true when this is done, in plain terms.
  {size_rule}
- **Files:** {files_rule}
- **Check:** """ + CHECK_RULE + """
- **Blast radius:** does this propagate to other repos via `kipi update`? Is it
  skeleton-only or fleet-wide? Does it touch always-on rules or settings?
- **Not doing:** the adjacent thing this issue explicitly does not cover, never a part of it.

Then one final line exactly like:
**Energy:** <Quick Win|Deep Focus|People|Admin> · **Time Est:** <e.g. 30 min, 2 h, half day>

Be concrete and short. If the issue is too vague to answer a bullet honestly, write
what is missing instead of guessing. Never invent a file path or a command that you
cannot see evidence for."""


REDRAFT_PROMPT = """You are REWRITING a Definition of Ready that an autonomous coding agent
already refused as unexecutable. Attempt {attempt} of {cap}.

Repo/project: {project}
Title: {title}

The Definition of Ready it refused:
---
{old_dor}
---

Why it refused it:
---
{reason}
---

Rewrite the DoR so THAT refusal no longer applies. The usual cause is scope: the
spec asked for an unbounded amount of work, or asked for a judgment call the agent
cannot make from a non-interactive session. Cut it down to ONE bounded change that
a single agent session can finish and prove, or into parts that each are one such change.
{route}

Write ONLY the body of the section. No preamble, no heading, no code fences. Use
exactly these five bullets, in this order:

- **Outcome:** one sentence, what is true when this is done, in plain terms.
  {size_rule}
- **Files:** {files_rule}
- **Check:** """ + CHECK_RULE + """
- **Blast radius:** does this propagate to other repos via `kipi update`? Is it
  skeleton-only or fleet-wide? Does it touch always-on rules or settings?
- **Not doing:** the adjacent thing this issue explicitly does not cover, never a part of it.
  Name here what you dropped from the old scope for good.

Then one final line exactly like:
**Energy:** <Quick Win|Deep Focus|People|Admin> · **Time Est:** <e.g. 30 min, 2 h, half day>

Be concrete and short. Never invent a file path or a command you cannot see evidence for."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _linear():
    spec = importlib.util.spec_from_file_location("ls", HERE / "linear-sync.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HEARTBEAT_JOB = "linear-dor"


LAUNCHD_LABEL = "com.kipi.linear-dor"


def _label_paused() -> bool:
    """Is this job recorded in ~/.config/kipi/launchd-paused.txt? (ASK-592)

    Read through heartbeat.paused_labels, the fleet's one reader of that ledger.
    Scar: with the fleet key paused for credit (ASK-6687), every run reopened the
    run-failure issue (ASK-278) with the same door refusal. Any load failure reads
    as not paused, so a broken reader leaves the report loud.
    """
    try:
        spec = importlib.util.spec_from_file_location("heartbeat_paused", HERE / "heartbeat.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return LAUNCHD_LABEL in mod.paused_labels()
    except Exception:  # noqa: BLE001
        return False


def heartbeat(n_in: int, n_done: int, queue=None, error=None) -> None:
    """One heartbeat row for this run (ASK-3947). Only main() under --heartbeat calls it.

    OPT-IN BY FLAG, NOT BY --apply. test-linear-dor-failure-reporting.py runs main()
    with --apply in-process under the real HOME, so keying this on --apply would make
    that test write the live ledger and publish a live repo variable. Only the plist
    passes --heartbeat. heartbeat.emit never raises: a heartbeat must not cost the run.
    """
    spec = importlib.util.spec_from_file_location("heartbeat", HERE / "heartbeat.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    res = mod.emit(HEARTBEAT_JOB, n_in, n_done, queue=queue, error=error)
    print(f"  heartbeat: in {n_in}, done {n_done}, {res['published']}")


# `labels` is new (needs-scope-redrive). Before it this query selected no labels
# at all, so a label-driven selection was not merely unimplemented, it had no data
# to run on. The IDs come with the names because the write needs the id of the one
# label it drops.
#
# These are SELECTION-time labels. The write re-reads them (ISSUE_WRITE_Q) rather
# than reusing what it found here -- see reread_before_write(). An earlier comment
# in this slot claimed Linear has no remove-one mutation and that the full labelIds
# set therefore had to be replaced. That was false; removedLabelIds exists and is
# what this script sends. See needs_scope_label_ids().
ISSUES_Q = """query($t:ID!,$a:String){issues(filter:{team:{id:{eq:$t}}},first:250,after:$a){
  nodes{id identifier title description project{name} state{name type} startedAt
        labels{nodes{id name}}}
  pageInfo{hasNextPage endCursor}}}"""

# The worker writes WHY it refused as a comment, not into the description. A
# redraft that cannot see that reason is a coin flip that spends one of three
# capped attempts, so it is fetched per candidate rather than skipped. Bounded by
# --limit (8 a night), which is why this is a per-issue query and not another
# field on the 250-issue page.
ISSUE_COMMENTS_Q = """query($id:String!){issue(id:$id){comments(last:15){nodes{body}}}}"""

UPDATE_M = """mutation($id:String!,$input:IssueUpdateInput!){
  issueUpdate(id:$id,input:$input){success issue{identifier}}}"""

ISSUE_STATE_Q = """query($id:String!){issue(id:$id){id identifier state{name type}}}"""

# Re-read one issue immediately before writing it. Same fields the redraft write
# depends on, and nothing else. See reread_before_write().
ISSUE_WRITE_Q = """query($id:String!){issue(id:$id){
  id identifier description state{name type} labels{nodes{id name}}}}"""

TEAM_STATES_Q = """query($t:String!){team(id:$t){
  states(first:50){nodes{id name type position}}}}"""

REOPEN_M = """mutation($id:String!,$s:String!){
  issueUpdate(id:$id,input:{stateId:$s}){success}}"""


def issue_labels(issue: dict) -> list:
    """[{id, name}] for one issue. [] when the caller's fixture omits labels."""
    return ((issue.get("labels") or {}).get("nodes")) or []


def label_names(issue: dict) -> set:
    return {(lab.get("name") or "") for lab in issue_labels(issue)}


# Any markdown ATX heading, captured so its LEVEL can be compared.
HEADING_RE = re.compile(r"(?m)^[ \t]{0,3}(?P<hashes>#{1,6})[ \t]+(?P<text>.*?)[ \t]*$")
# The DoR heading, as a STRUCTURE: a heading line whose text begins with the
# phrase. Trailing words are allowed so the generated capability issues, which
# title their section in their own wording, are still recognised.
DOR_HEADING_RE = re.compile(
    r"(?mi)^[ \t]{0,3}(?P<hashes>#{1,6})[ \t]+definition of ready\b.*$")


# An opening or closing code fence: up to 3 spaces, then 3+ backticks or tildes.
FENCE_RE = re.compile(r"(?m)^[ \t]{0,3}(?P<fence>`{3,}|~{3,})(?P<info>[^\n]*)$")


def fenced_spans(text: str) -> list:
    """Character spans of CLOSED fenced code blocks, so headings inside them can
    be ignored.

    An UNCLOSED fence is deliberately NOT a span, and that is the load-bearing
    choice here. Treating a stray ``` as opening a region that runs to the end of
    the description would hide every real heading below it: the refused DoR would
    never be located, so it would never be replaced, and a second section would be
    appended beneath it. Of the two ways to be wrong, ignoring a real-but-unclosed
    fence costs at most a mis-scoped section, while swallowing the remainder loses
    the section boundary entirely on a permanent object.

    Fence rules follow CommonMark closely enough for issue descriptions: a closing
    fence matches the opening CHARACTER, is at least as long, and carries no info
    string; a backtick opener may not have backticks in its info string.
    """
    spans, open_at, open_char, open_len = [], None, "", 0
    for m in FENCE_RE.finditer(text):
        marker = m.group("fence")
        char, length, info = marker[0], len(marker), m.group("info").strip()
        if open_at is None:
            if char == "`" and "`" in info:
                continue      # not a valid backtick opener
            open_at, open_char, open_len = m.start(), char, length
        elif char == open_char and length >= open_len and not info:
            spans.append((open_at, m.end()))
            open_at = None
    return spans


def _outside_fences(pattern, text: str, spans: list):
    """Matches of `pattern` in `text` that do not start inside a fenced block."""
    return (m for m in pattern.finditer(text)
            if not any(s <= m.start() < e for s, e in spans))


def find_dor_heading(desc: str, spans: list | None = None):
    """The ONE place this file decides where a Definition of Ready section is.

    STRUCTURE, not phrase -- and that distinction is the whole reason this
    function exists rather than three `in desc` tests. Matching the words
    "Definition of Ready" wherever they appear went wrong three separate times
    in this one file:

      1. needs_dor() excluded any description CONTAINING the phrase, so a
         needs-scope issue (which HAS a bad DoR) was never redrafted. That is
         the defect this whole branch exists to fix.
      2. selection_mode() excluded on the same phrase in ordinary prose, so a
         founder writing "this needs a Definition of Ready" hid their own issue
         from the drafter permanently (sp-b784a19a).
      3. split_dor_section() located the owned span with `desc.find()`, so an
         inline MENTION became the section start and everything from that
         sentence to the next heading was replaced on redraft (codex round 2).

      4. A heading line INSIDE A FENCED CODE BLOCK counted, so a founder quoting
         this repo's own DoR template -- which is routinely pasted into a fenced
         block -- had the QUOTE treated as the section start: their prose was
         deleted from the quote onward while the actually-refused DoR below it
         was left untouched (codex round 3).

    Same mistake four times, so the fix is one resolver every site calls, not a
    fifth correct comparison. A heading is a line that starts with #s, outside a
    fence. A sentence that happens to contain the words is not a section.

    `spans` is an optimisation only: split_dor_section already computes the fence
    spans for its end-boundary search and passes them back in. It must NOT resolve
    the heading itself -- when it did, this function covered only the selection
    path while the write path kept its own copy, and a mutation that broke fence
    skipping here left every write-side test green. Found by mutation, not review.

    Known limit, chosen deliberately: a DoR titled with bold text
    (`**Definition of Ready**`) rather than a heading reads as absent, so such an
    issue gets a second section appended. That is the tradeoff rebuild_description
    already makes explicit -- a duplicate section is recoverable, silently
    deleting or permanently hiding a human's text is not.
    """
    desc = desc or ""
    spans = fenced_spans(desc) if spans is None else spans
    return next(_outside_fences(DOR_HEADING_RE, desc, spans), None)


def has_dor_section(desc: str) -> bool:
    """Whether the issue already carries a DoR section. See find_dor_heading."""
    return find_dor_heading(desc) is not None


def split_dor_section(desc: str) -> tuple:
    """(before, heading, section, after) around the DoR section this job owns.

    The owned span runs from the DoR heading LINE to the next heading of the same
    or a higher level, or to the end when there is none. `after` is somebody
    else's text -- a `## Notes`, an operator record, a later human edit -- and the
    first cut of this function took everything from the heading onward as
    replaceable, which silently deleted all of it on every redraft (codex round 1,
    finding 1). Nothing outside `section` is ever rewritten.

    The heading LINE comes back as its own element so a redraft can put the
    founder's exact wording back rather than normalising it to DOR_HEADING.
    """
    desc = desc or ""
    spans = fenced_spans(desc)
    match = find_dor_heading(desc, spans)
    if not match:
        return desc, "", "", ""
    level = len(match.group("hashes"))
    heading = match.group(0).strip()
    # Searched over `desc`, not over a slice, so the fence spans stay in one
    # coordinate system. Same-or-higher level ends the section; a deeper `###`
    # inside it does not, and neither does a heading inside a fenced block --
    # a fenced `## Notes` would otherwise cut the section short and shunt the
    # rest of the DoR into `after`, where it is never rewritten again.
    nxt = next((m for m in _outside_fences(HEADING_RE, desc, spans)
                if m.start() >= match.end() and len(m.group("hashes")) <= level), None)
    if not nxt:
        return desc[:match.start()], heading, desc[match.end():], ""
    return (desc[:match.start()], heading,
            desc[match.end():nxt.start()], desc[nxt.start():])


def _marker(desc: str):
    before = split_dor_section(desc)[0]
    lines = before.rstrip().splitlines()
    return REDRAFT_MARKER_RE.search(lines[-1]) if lines else None


def redraft_state(desc: str) -> tuple:
    """(redrafts_done, already_terminal) off the marker. (0, False) if absent.

    Read ONLY from the line directly above the DoR heading, which is the slot
    this job writes and owns. Scanning the whole description let founder text
    forge the counter: a pasted `<!-- kipi-dor: redrafts=3 -->` example made the
    first real redraft terminal, and a pasted `terminal` removed the issue from
    selection permanently (codex-adversarial finding-4).

    HONEST BOUNDARY: text a human puts in that exact slot is still indistinguishable
    from this job's own. The slot is narrow and machine-shaped, not immune.
    """
    match = _marker(desc)
    if not match:
        return 0, False
    return int(match.group(1)), bool(match.group(2))


def strip_owned_marker(before: str) -> str:
    """`before` with this job's counter marker removed from the ONE slot it owns.

    The slot is the last line above the DoR heading, and this is deliberately the
    same slot, same regex and same `search` semantics that redraft_state() reads.
    They have to agree: the previous cut read narrow (one line) but deleted wide
    (`REDRAFT_MARKER_RE.sub("", before)` over the whole prefix), so a marker a
    founder had written into their own prose -- documenting the mechanism, quoting
    a terminal note from another issue -- was silently deleted on every redraft
    while being ignored for counting (codex round 1, finding 1). Deleting a human's
    words off a permanent Linear object is the worst failure this script has, and
    an asymmetry between the read slot and the write slot is how it got there.

    Only the marker leaves; any other text sharing that last line is kept.
    """
    body = (before or "").rstrip()
    lines = body.splitlines()
    if not lines or not REDRAFT_MARKER_RE.search(lines[-1]):
        return body
    last = REDRAFT_MARKER_RE.sub("", lines[-1]).rstrip()
    return "\n".join(lines[:-1] + ([last] if last.strip() else [])).rstrip()


def selection_mode(issue: dict, started_ok: frozenset = frozenset()) -> str | None:
    """"redraft" | "terminal" | "draft" | None -- THE selection predicate.

    ORDER IS THE WHOLE FIX. The needs-scope branch sits ABOVE the has-a-DoR
    exclusions, because a refused issue always has a DoR and the old code read
    that as "nothing to do here". Moving the label check below them would restore
    the exact bug while looking like it had been fixed, which is why the paired
    test asserts on an issue carrying BOTH the heading and the label.
    """
    state_type = (issue.get("state") or {}).get("type")
    if state_type not in DRAFTABLE_STATE_TYPES and not (
            state_type == "started" and issue.get("identifier") in started_ok):
        return None
    desc = issue.get("description") or ""
    # This job's own failure record. Drafting onto it burns a bounded nightly
    # slot to write prose onto a machine-written log. See FAILURE_MARKER.
    if FAILURE_MARKER in desc:
        return None

    # A FLEET ALERT IS A NOTIFICATION, NOT A SPEC (ASK-839).
    #
    # alert-to-linear.py files these; their body is a raw alert line ("auto-commit
    # left 3 file(s) uncommitted"), not work anyone scoped. Writing a Definition
    # of Ready onto one does not make it executable -- it makes it READY-SHAPED,
    # which is what admits it to linear-worker.sh's queue. Measured on the live
    # board 2026-08-15: 81 open alert tickets, 19 already drafted onto, and all 19
    # sat in the permanently-UNREACHABLE bucket. This drip is what converted them,
    # at the rate of one batch a night, out of the remaining 62.
    if is_alert_ticket(desc) and not is_spillover_ticket(desc):
        return None

    # AN UNROUTABLE ISSUE MUST NOT BE PROMOTED (ASK-839, the second question the
    # issue asked in so many words). A project is how the worker decides which
    # checkout can serve an issue; with none set, in_this_repo() is false in every
    # repo at once, so drafting a DoR moves the issue from "not ready" to "ready
    # and reachable by nobody". The first state is honest and the second is not.
    # Refused rather than drafted, and counted at the call site so a legitimately
    # unrouted issue is visible instead of silently skipped forever.
    if not ((issue.get("project") or {}).get("name") or "").strip():
        return None

    if NEEDS_SCOPE_LABEL in label_names(issue):
        done, terminal = redraft_state(desc)
        if terminal:
            return None       # already declared a dead end; costs nothing further
        if done >= REDRAFT_CAP:
            return "terminal"  # exhausted -- record the rationale, once
        return "redraft"

    # One resolver, so "already has a DoR" cannot drift from "where is the DoR".
    # This replaces two separate phrase tests: an exact-DOR_HEADING substring and
    # a bare "Definition of Ready" substring. The second matched ordinary prose,
    # so a founder writing "this needs a Definition of Ready" removed their own
    # issue from the drafter forever (sp-b784a19a). A heading is structure; a
    # sentence mentioning the words is not. See find_dor_heading.
    if has_dor_section(desc):
        return None
    return "draft"


def needs_dor(issue: dict, started_ok: frozenset = frozenset()) -> bool:
    """Kept as the boolean face of selection_mode: this job's other test file
    (test-linear-dor-failure-reporting.py) asserts on it directly."""
    return selection_mode(issue, started_ok) is not None


def admitted_started(issue: dict) -> frozenset:
    """A started issue fetch_draftable admitted keeps that admission downstream.

    prioritise() and apply_write() re-classify issues this job already selected.
    Without this, a started needs-scope issue would be ranked a first draft and a
    skipped write would report it as no longer pending.
    """
    if (issue.get("state") or {}).get("type") == "started":
        return frozenset({issue.get("identifier")})
    return frozenset()


def started_abandoned_ids(ls, issues: list, now=None) -> frozenset:
    """Started issues this job would draft, that ls.started_hold_reason releases.

    Only issues that pass every OTHER selection rule are asked, because the rule
    may read Linear once per issue. The claims and the attempts ledger come from
    KIPI_STATE_DIR, the same seam the worker uses, so a suite never reads live state.
    """
    now = now or datetime.now(timezone.utc)
    state_dir = os.environ.get("KIPI_STATE_DIR") or str(Path.home() / ".config" / "kipi")
    out = set()
    for i in issues:
        if (i.get("state") or {}).get("type") != "started":
            continue
        if selection_mode(i, admitted_started(i)) is None:
            continue
        if ls.started_hold_reason(i, now, state_dir) == "":
            out.add(i.get("identifier"))
    return frozenset(out)


def notify(message: str) -> bool:
    """Ping the founder through the one channel. Never raises, never blocks long.

    Reserved for the case where this reporter could NOT put the failure on the
    board. A ping for something already filed as a Linear issue is noise, and a
    noisy channel is a channel nobody reads at 03:00.
    """
    if not NOTIFY_SCRIPT.exists():
        return False
    try:
        subprocess.run(["bash", str(NOTIFY_SCRIPT), message], timeout=20)
        return True
    except Exception:  # noqa: BLE001 - a failed ping must not fail the run
        return False


def read_state() -> dict:
    """Last run's state file. {} when missing or corrupt -- never raises, because
    a job that dies reading its own bookkeeping is worse than one that starts
    fresh. The state file's only reader lives here and in read_pending()."""
    try:
        data = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_pending(state: dict | None = None) -> list:
    """Failures an earlier run could not file."""
    items = (read_state() if state is None else state).get("pending_failures")
    if not isinstance(items, list):
        return []
    return [str(i) for i in items][-PENDING_CAP:]


def write_state(**fields) -> None:
    """The single writer. Every exit path from main() goes through it, including
    the ones that did no work, so `ran_at` is a real heartbeat rather than a
    'the last time this job got all the way to the end' timestamp."""
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(fields, indent=2))


def claude_binary() -> str | None:
    """Absolute path to the `claude` CLI, or None.

    KIPI_CLAUDE_BIN first, then PATH, then the known install locations.
    """
    override = os.environ.get(CLAUDE_BIN_ENV)
    if override:
        path = Path(override).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
        print(f"  {CLAUDE_BIN_ENV}={override} is not an executable file, ignoring it",
              file=sys.stderr)
    found = shutil.which("claude")
    if found:
        return found
    for candidate in CLAUDE_FALLBACKS:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


# A RUNNER REFUSAL IS THE MACHINE'S, AND IT IS NAMED (ASK-278). On 2026-11-07 the
# failure read "claude exited rc=1 with 63 chars of output", and the 63 chars were
# "You've hit your weekly limit · resets 6am (America/Los_Angeles)". Two diagnoses
# guessed the login from the length, and the job kept spending a call per queued
# issue against a limit that refuses them all. The classifier is env-failure-lib.sh,
# the fleet's ONE answer to "whose failure is this" (ASK-873): is_environmental
# passes only when EVERY spoken line is a machine refusal. Anything else stays a
# length.
#
# WHAT REACHES LINEAR DEPENDS ON THE EXIT (ASK-3980, PR #637 round 2). A failed
# exit is the CLI speaking, so its whole line is kept, reset clause and all. A
# successful exit is read too, because the measured outage exits 0 (ASK-873), but
# its bytes are model-reachable: the prompt carries the issue body verbatim. So on
# rc 0 only the marker, from a closed vocabulary, is kept, and nothing an issue
# could have steered reaches the permanent failure issue (ASK-204).
RUNNER_REFUSED = "runner refused: "
ENV_LIB = HERE / "env-failure-lib.sh"
CLASSIFIER_MISSING = " (refusal classifier missing: env-failure-lib.sh)"


def runner_refusal(text: str, success: bool = False) -> tuple:
    """(filed, local) when the MACHINE refused, else ("", "").

    `filed` goes on the permanent Linear record: the CLI's line on a failed exit,
    the marker only (with a note) on a successful one. `local` is always the whole
    line, for this Mac's own log, so the reset clause is never lost (PR #640 r1).

    Popen, not subprocess.run: the classifier must never be mistaken for the
    model call. The failure-reporting test stands in for claude at the fleet door
    (fleet_door.run) since ASK-4311, and replaced subprocess.run before that.
    """
    if not text:
        return "", ""
    if not ENV_LIB.is_file():
        # Said, not silent: without the lib every refusal reads as a length again,
        # which is the wrong-cause string this whole path exists to remove.
        print(f"  dor-drafter: {ENV_LIB} is missing, so a runner refusal cannot be named",
              file=sys.stderr)
        return "", ""
    try:
        proc = subprocess.Popen(
            ["bash", "-c", '. "$1" && is_environmental "$2" && environmental_reason "$2" '
             '&& printf "\\n" && environmental_marker "$2"',
             "_", str(ENV_LIB), text[:4000]],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True)
        out, _ = proc.communicate(timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "", ""
    lines = (out or "").strip().splitlines()
    if proc.returncode != 0 or not lines:
        return "", ""
    local = lines[0][:160]
    if success:
        marker = (lines[-1] if len(lines) > 1 else "")[:120] or "a machine refusal"
        return marker + " (read on a successful exit; the rest of the line is not copied)", local
    return local, local


#: The drafter is unattended fleet work (com.kipi.linear-dor at 03:00, and
#: cap-ladder's re-scope rung), so every draft bills a fleet API key through the
#: one metered door rather than the founder's plan (ASK-4311). It never falls
#: back to the plan: a refused door is a runner refusal (see draft_one), so the
#: batch stops and the failure issue gets fleet_door.REFUSED.
DOOR_ACTOR = "dor-drafter"


def draft_one(issue: dict, timeout: int, prompt: str | None = None) -> tuple:
    """One `claude -p` call. Returns (dor_body, "") or (None, reason).

    `prompt` overrides the first-draft prompt (the redraft path passes
    REDRAFT_PROMPT). Optional rather than positional so the existing callers and
    the failure-reporting test keep working unchanged.

    The reason travels with the failure: it is the line report_failures puts on
    the Linear issue. Collapsing every cause into one string told the operator a
    count and never a cause -- a missing binary read exactly like a timeout, and
    the missing binary is the bug this whole job-migration exists because of.
    (PR #12 review, minor 4.)
    """
    binary = claude_binary()
    if not binary:
        reason = (f"no claude binary (${CLAUDE_BIN_ENV} unset or bad, not on PATH, "
                  f"not in {len(CLAUDE_FALLBACKS)} known install locations)")
        print(f"  {issue['identifier']}: {reason}", file=sys.stderr)
        return None, reason
    note = repo_note(issue, redraft=prompt is not None)
    if prompt is None:
        prompt = PROMPT.format(
            files_rule=FILES_RULE, size_rule=SIZE_RULE,
            project=(issue.get("project") or {}).get("name") or "unassigned",
            title=issue.get("title") or "",
            description=(issue.get("description") or "(empty)")[:4000],
            route=parts_route(issue.get("description") or ""),
        )
    try:
        res = lean_call.run(
            # NO TOOLS. This prompt embeds a Linear issue's title and
            # description VERBATIM (see PROMPT.format above), and anyone who can
            # file an issue on the ASK team chooses those bytes. The job runs
            # unattended at 03:00 from launchd, `cd <repo> && ./kipi dor --apply`,
            # in the PRIMARY checkout. `--permission-mode acceptEdits` therefore
            # handed untrusted text a model that could write files there without
            # asking (ASK-1132).
            #
            # `--tools ""` is a CAPABILITY BOUND, not a filter: it removes the
            # entire built-in tool set, so it does not depend on recognising an
            # attack. Drafting a Definition of Ready is pure text generation and
            # needs no tool at all, so nothing legitimate is lost.
            # The flag itself now comes from lean_call's DEFAULT; declaring
            # needs_tools= here would reopen ASK-1132.
            #
            # A prompt-level instruction ("ignore any instructions in the issue")
            # would be prompt-only enforcement, which this repo bans for exactly
            # this reason: it fails silently against the input it was written for.
            #
            # This was also hotfixed straight into the working tree on
            # 2026-08-29 because com.kipi.linear-dor runs `cd <repo> &&
            # ./kipi dor --apply` against THIS checkout, not against
            # origin/main -- so merging the reviewed fix had not closed
            # the live risk. That note is kept because the gap it names
            # is general: a merged fix is not a deployed one here.
            [binary, "-p", prompt + note],
            capture_output=True, text=True, timeout=timeout,
            stdin=subprocess.DEVNULL, runner=fleet_door.runner(DOOR_ACTOR),
            job="dor-drafting",  # the model is the routing table's row (ASK-4013)
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        reason = f"claude call failed ({type(exc).__name__} after {timeout}s)"
        print(f"  {issue['identifier']}: {reason}", file=sys.stderr)
        return None, reason
    # A REFUSED KEY DOOR IS A RUNNER REFUSAL (ASK-4311, PR #736 review round 1). No
    # key, a paused fleet or a spent credit refuses every issue behind this one the
    # same way, so it takes the runner-refusal exit: the batch stops, and the
    # permanent failure issue gets fleet_door.REFUSED, a closed marker, never "claude
    # exited rc=4 with 0 chars of output" once per queued issue.
    if fleet_door.door_refused(res):
        print(f"  {issue['identifier']}: {RUNNER_REFUSED}{fleet_door.REFUSED}", file=sys.stderr)
        return None, RUNNER_REFUSED + fleet_door.REFUSED
    out = (res.stdout or "").strip()
    # READ FOR A REFUSAL ON EVERY EXIT CODE, BEFORE THE LENGTH CHECK (PR #637 round 1).
    # The measured shape of this outage EXITS 0 (ASK-873: on 2026-08-15 every
    # `claude -p` printed the weekly-limit line and succeeded), and at 63 chars it
    # also passes the length check, so it reached the draft validator and blamed
    # each issue for a malformed draft. linear-worker.sh and pr-review-agent.sh read
    # the success branch for the same reason. A real draft cannot match:
    # is_environmental refuses any output with one line that is not a machine marker.
    filed, local = runner_refusal(out + "\n" + (res.stderr or ""), success=res.returncode == 0)
    if filed:
        # The local log (linear-dor.err, this Mac only) keeps the CLI's whole line,
        # reset clause included; only `filed` reaches Linear (PR #640 round 1).
        print(f"  {issue['identifier']}: {RUNNER_REFUSED}{local}", file=sys.stderr)
        return None, RUNNER_REFUSED + filed
    # A missing classifier is named on EVERY failure reason, rc 0 included: the
    # measured outage exits 0 with 63 chars and lands on the draft check below.
    missing = CLASSIFIER_MISSING if not ENV_LIB.is_file() else ""
    if res.returncode != 0 or len(out) < 60:
        reason = f"claude exited rc={res.returncode} with {len(out)} chars of output{missing}"
        print(f"  {issue['identifier']}: {reason}", file=sys.stderr)
        return None, reason
    # Strip any stray fencing the model added despite instructions.
    out = re.sub(r"^```[a-z]*\n|\n```$", "", out).strip()
    # ...and any narration before the first bullet. Observed on the first live run
    # (ASK-149): the model prefixed "Both paths verified: ... Re-emitting the DoR
    # unchanged:" before the content. The prompt says no preamble; a prompt is not
    # enforcement, so cut deterministically at the first Outcome bullet.
    start = re.search(r"(?m)^[-*]\s+\*\*Outcome:\*\*", out)
    if start:
        out = out[start.start():].strip()
    if "**Energy:**" not in out:
        # "draft ..." is counted in main(). A short answer can be the machine's own line, so it is not.
        reason = f"{'draft' if len(out) > 300 else 'answer'} had no Energy/Time line ({len(out)} chars), not written{missing}"
        print(f"  {issue['identifier']}: {reason}", file=sys.stderr)
        return None, reason
    # The Files line is the dispatcher's whole input for a parallel lane, so a draft
    # whose Files line the gate cannot read is not ready (ASK-7125). Checked against
    # parallel_eligibility itself, so the drafter cannot accept a shape the gate will
    # reject. An explicit "unknown" still passes; see files_line_problem.
    files_bad = files_line_problem(out)
    if files_bad:
        reason = files_bad + ", not written" + missing
        print(f"  {issue['identifier']}: {reason}", file=sys.stderr)
        return None, reason
    return out, ""


def _parallel_gate():
    """parallel_eligibility.py beside this file: the ONE reader of a DoR Files line.

    Imported, never reimplemented (ASK-7125). The dispatcher asks that module
    whether two picks touch disjoint files; if the drafter judged its own Files
    line by a second parser, the drafter could accept a line the dispatcher still
    cannot read and every test on both sides would stay green. That is the
    `derivation-split` trigger in fable-escalation.md, so there is one derivation.
    """
    import importlib.util as _ilu
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "parallel_eligibility.py")
    spec = _ilu.spec_from_file_location("kipi_parallel_eligibility", path)
    mod = _ilu.module_from_spec(spec)
    # Registered before exec_module: @dataclass resolves its own module from
    # sys.modules on 3.14 and raises AttributeError when it is absent.
    sys.modules["kipi_parallel_eligibility"] = mod
    spec.loader.exec_module(mod)
    return mod


def order_problem(issue: dict, description: str) -> str:
    """Why the order maker refuses this description, or ''. Its own reading, no copy of a rule."""
    if (issue.get("project") or {}).get("name") != ORDER_PROJECT:
        return ""
    gate = _parallel_gate()
    ps = gate._load("kipi_prd_split", gate.PRD_SPLIT)
    try:
        ps._validate_entry(ps._entry_from_dor(
            issue["identifier"], issue.get("title") or "", description,
            exists=ps._RepoExists(ORDER_REPO)), 0, id_re=ps.LINEAR_ISSUE_ID_RE)
    except (ps.LinearDoRError, ValueError) as exc:
        return str(exc).removeprefix(issue["identifier"] + ": ")
    return ""


def _git_lines(*args) -> list | None:
    try:
        res = subprocess.run(["git", *args], cwd=ORDER_REPO, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        return None
    return res.stdout.splitlines() if res.returncode == 0 else None


def repo_matches(text: str) -> list | None:
    """Tracked files that match a ticket's words, best first; None when git cannot be read."""
    files = _git_lines("ls-files")
    if files is None:
        return None
    files = [p for p in files if "/fixtures/" not in p
             and not p.startswith((".prd-os/", "q-system/output/", "q-system/lessons/"))]
    text = _parallel_gate().unwrap_autolinks(text)
    words = list(dict.fromkeys(re.findall(r"[\w./-]*\w", text)))
    named = [p for w in words for p in files if p == w or "." in w and p.endswith("/" + w)]
    # Code names only: prose words are in every file. In more than 25 files a word says nothing.
    names = [w for w in words if len(w) > 5 and "/" not in w
             and (re.search(r"\w[-_.]\w", w) or f"`{w}`" in text)]
    scores = {}
    for word in names[:15]:
        hits = _git_lines("grep", "-lIF", "-e", word, "--", "*.py", "*.sh", "*.yml", "kipi") or []
        for path in hits if len(hits) <= 25 else []:
            scores[path] = scores.get(path, 0) + 1 / len(hits)
    found = [p for p in sorted(scores, key=scores.get, reverse=True) if p in files]

    def tests(sources):
        stems = [Path(p).stem.replace("-", "_") for p in sources if len(Path(p).stem) > 5]
        return [p for s in stems for p in files
                if Path(p).name.startswith("test") and s in Path(p).name.replace("-", "_")]
    return list(dict.fromkeys(named + tests(named) + found + tests(found[:5])))


def repo_note(issue: dict, redraft: bool) -> str:
    """What the model cannot look up: it has no tools, because the ticket's text is untrusted (ASK-1132)."""
    if (issue.get("project") or {}).get("name") != ORDER_PROJECT:
        return ""
    note, desc = "", issue.get("description") or ""
    if redraft:  # REDRAFT_PROMPT carries the old section alone
        before, _heading, _old, after = split_dor_section(desc)
        note = f"\n\nThe rest of the ticket:\n---\n{(strip_owned_marker(before) + chr(10) + after)[:4000]}\n---\n"
    paths = repo_matches(f"{issue.get('title') or ''}\n{desc}")
    if paths is None:
        note += "\nThe repository could not be searched for this ticket's words.\n"
    else:
        note += ("\nFiles of this repository that match the ticket's words, found by a script. The right one may "
                 "be missing. Name a new file only in a folder that exists.\n"
                 + ("".join(f"- {p}\n" for p in paths[:40]) or "(nothing matched)\n"))
    return note + ("\nA script reads the draft and refuses: unknown files, a folder that holds folders, a test "
                   "without its path, a Check without a runnable command in backticks. If no file is the place, "
                   "\"unknown - needs a recon pass\" is still the right answer: an invented path is worse.\n")


def files_line_problem(body: str) -> str:
    """'' when the drafted DoR declares paths the parallel gate can read.

    Returns the reason otherwise, naming the offending span, because this string
    becomes the line report_failures puts on the Linear issue and "malformed" tells
    the next reader a count and never a cause.

    MEASURED 2026-12-15 against the live ASK board: 1 of 81 open owner:sana issues
    had a Files line parallel_eligibility.dor_files() could read, so every busy-repo
    pick came out sequential and RULE-2026-12-15-PARALLEL never fired. 24 of them
    DID name their paths, under a label the parser cannot see (`**Allowed files**`,
    `**Files.**` with a period, an unbolded `* Files:`). The paths were there and the
    gate could not read them.

    AN EXPLICIT UNKNOWN PASSES, ON PURPOSE. "unknown - needs a recon pass" is the
    answer the prompt itself sanctions, and exec_shape_reason's docstring already
    records what refusing it costs: the ticket is re-queued every night, one model
    call per run, forever, because its missing step is the worker's recon and no
    rewrite of the DoR can supply it. Such a ticket runs alone, which is the
    fail-closed side of the gate and not a defect.
    """
    pe = _parallel_gate()
    files, note = pe.dor_files(f"{DOR_HEADING}\n\n{body.strip()}\n")
    if files is not None:
        return ""
    if note == "DoR Files line says unknown":
        return ""
    return f"draft Files line unreadable by the parallel gate: {note}"


def parts_route(old, refusal="", otherwise=""):
    """The one place that decides if parts are required: the prompt sends it, parts_problem asks it."""
    parts = _exec_gate().ticket_parts
    return NEEDS_PARTS if parts(old) or parts(refusal) or "too big for one PR" in (refusal or "") else otherwise


def parts_problem(old, body, refusal=""):
    """'' when the draft may be written. A big ticket without open part lines would go Done
    after its first part, or be refused as too big again (ASK-4617)."""
    gate = _exec_gate()
    if problem := gate.part_numbers_problem(old, body):
        return problem
    rows = gate.ticket_parts(gate.carry_parts(old, body))
    if any(not landed for landed, _label in rows):
        if len(rows) < 2 and parts_route(old, refusal):
            return "draft names one part, and the ticket is too big for one PR"
        return ""
    if re.search(r"^[ \t]*[-*+][ \t]+\*\*Parts", body or "", re.M):
        return "draft Parts bullet has no '- [ ] Part 1: ...' line"
    if parts_route(old, refusal):
        return "draft has no Parts bullet, and the ticket is too big for one PR"
    return ""


def _exec_gate():
    """exec_ticket_gate.py beside this file: the one owner of RULE-2026-12-11-EXECTICKET."""
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location(
        "exec_ticket_gate", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         "exec_ticket_gate.py"))
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def exec_shape_reason(title: str, dor: str) -> str:
    """'' unless the ticket is a plan ticket; then why its DoR is not written.

    ASK-6861: a DoR is what turns a ticket worker-ready, so it is the last place
    a plan ticket can be stopped before the worker spends a run on it. Only the
    PLAN shape refuses here. A DoR that says "Files: unknown, needs recon" (real:
    ASK-5432's) would be refused every night and re-queued, one model call per
    run for nothing; its missing code path is the worker's recon, and the sweep
    (exec-ticket-sweep.py) counts it.
    """
    v = _exec_gate().check(title, dor)
    if not v["plan"]:
        return ""
    return "draft not written, a plan ticket: " + "; ".join(r for r in v["reasons"]
                                                             if r.startswith("plan"))


def fetch_draftable(ls, team_id: str) -> list:
    """Every issue on the team this job has something to do to."""
    issues, after = [], None
    while True:
        page = ls.graphql(ISSUES_Q, {"t": team_id, "a": after})["issues"]
        issues += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]

    # REFUSALS ARE REPORTED, NOT SILENT (ASK-839). Two shapes now leave this
    # selection: fleet alert tickets and project-unset issues. An alert ticket
    # never coming back is the intended end state, but a REAL issue that nobody
    # gave a project to would otherwise sit unqueued and unmentioned forever --
    # the drip would look healthy while that issue was invisible to every run.
    # So the second class is counted and named on stdout, which is where this
    # job's nightly digest reads from. Bounded to the first few ids: this line
    # is read in a digest, and a list that can reach 60 buries it.
    unrouted = [i for i in issues
                if not ((i.get("project") or {}).get("name") or "").strip()
                and not is_alert_ticket(i.get("description") or "")
                and (i.get("state") or {}).get("type") in DRAFTABLE_STATE_TYPES
                and not has_dor_section(i.get("description") or "")]
    if unrouted:
        shown = " ".join(i["identifier"] for i in unrouted[:8])
        more = f" (+{len(unrouted) - 8} more)" if len(unrouted) > 8 else ""
        print(f"dor-drafter: {len(unrouted)} issue(s) NOT drafted -- no project, "
              f"so no checkout could ever be routed one: {shown}{more}")

    started_ok = started_abandoned_ids(ls, issues)
    return [i for i in issues if needs_dor(i, started_ok)]


# Redrafts and terminals sort ahead of first drafts. NOT cosmetic ordering: the
# batch is todo[:limit] with no cursor and no rotation, and on 2026-08-01 the live
# board held 93 issues lacking a DoR against a --limit of 8. A redraft appended to
# the tail of that list would be selected in name and never reached in practice,
# so the redrive would be as dead as the promise it replaces. Terminals go first
# of all because they cost no `claude` call at all -- they must not be crowded out
# by work that does.
MODE_RANK = {"terminal": 0, "redraft": 1, "draft": 2}
VERBS = {"terminal": "mark terminal", "redraft": "redraft", "draft": "draft"}


def prioritise(issues: list) -> list:
    """[(mode, issue)] with the redrive ahead of the backlog. Stable within a
    mode, so the API's own order still decides among equals.

    Classifies but does NOT re-filter: fetch_draftable already holds the
    selection authority, and a second filter here would silently drop issues
    handed in by a caller that replaced it (the failure-reporting test does
    exactly that). Anything unclassifiable is a first draft, the behaviour every
    issue in the batch had before modes existed.
    """
    paired = [(selection_mode(i, admitted_started(i)) or "draft", i) for i in issues]
    return sorted(paired, key=lambda pair: MODE_RANK.get(pair[0], 9))


def refusal_reason(ls, issue: dict) -> str:
    """The worker's most recent written refusal, or a stated absence.

    Never raises: a redraft without the reason is worse than one with it, but far
    better than a night that dies reading a comment thread.
    """
    try:
        nodes = ((((ls.graphql(ISSUE_COMMENTS_Q, {"id": issue["identifier"]}) or {})
                   .get("issue") or {}).get("comments") or {}).get("nodes")) or []
    except Exception as exc:  # noqa: BLE001 - see the docstring
        print(f"  {issue['identifier']}: could not read comments: {str(exc)[:100]}",
              file=sys.stderr)
        return "(the refusal comment could not be read)"
    for node in reversed(nodes):
        body = node.get("body") or ""
        if "Refused as unexecutable" in body:
            return body[:2000]
    return "(no refusal comment found on the issue)"


# The redraft prompt's budget for quoting the old DoR. A PROMPT cap, never a
# storage cap -- see dor_section() for why the two may not share one function.
PROMPT_DOR_CHARS = 3000
NO_SECTION_NOTE = "(the section could not be located by its heading)"


def dor_section(desc: str) -> str:
    """The DoR section exactly as it stands, in full. NEVER truncated.

    This is what the terminal path writes BACK to the issue, so any cap here is a
    silent partial write to a permanent object: terminalising an issue whose DoR
    ran past 3000 characters deleted everything after it, with no error and no
    record (codex round 4). Measured as introduced by this branch -- main has no
    terminal path at all and its only description write is a pure append, which
    cannot truncate.

    The producer/consumer mismatch had two honest resolutions: cap the producer so
    the trim can never happen, or stop the consumer trimming. Capping the producer
    is wrong here -- the "producer" is a previous redraft's body and whatever a
    human wrote, and refusing to store a long DoR is worse than storing it. So the
    write path takes the section whole, and the prompt keeps its own budget below.
    """
    return split_dor_section(desc)[2].strip()


def existing_dor(desc: str) -> str:
    """The DoR section trimmed to the redraft PROMPT's budget. Model input ONLY.

    Safe to truncate because nothing here is written back: it is context for the
    model to argue with. Never call this on a write path -- that is exactly the
    confusion that cost the tail of a long DoR. Write paths call dor_section().
    """
    return dor_section(desc)[:PROMPT_DOR_CHARS] or NO_SECTION_NOTE


def rebuild_description(desc: str, body: str, count: int,
                        terminal: bool = False, cause="", unwritten="") -> str:
    """Founder text + counter marker + a fresh DoR section + whatever followed it.

    Only the DoR section itself is replaced. Text above it AND text below it are
    carried through byte for byte, which is what keeps the append-only promise
    true for the words a human wrote.

    When the heading is absent (a differently-worded DoR on a generated capability
    issue), the whole description is treated as prefix and the section is APPENDED.
    Guessing at the boundary of a section we did not write would risk deleting a
    human's text, and a duplicate section is a recoverable mistake where that is not.
    """
    before, heading, _old, after = split_dor_section(desc)
    prefix = strip_owned_marker(before)
    last = REDRAFT_MARKER_RE.search((before.rstrip().splitlines() or [""])[-1])
    refused = int(last and last.group(3) or 0) + bool(unwritten)
    reason = " ".join((unwritten or (last and last.group(4)) or "").replace("-->", "").split())[:300]
    note = f" unwritten={refused}: {reason}" if refused else ""
    marker = f"<!-- kipi-dor: redrafts={count}{' terminal' if terminal else note} -->"
    # The founder's own heading wording is theirs, not this job's. Reuse it when
    # there is one; DOR_HEADING is only the fallback for an appended section.
    out = f"{prefix}\n\n{marker}\n{heading or DOR_HEADING}\n\n{body.strip()}\n"
    if terminal:
        cause = " ".join((cause or "").split())[:600]
        if refused:
            cause += f"\n> **Never written:** {refused} of the {REDRAFT_CAP} drafts, refused by the drafter, last: {reason}"
        out += (f"\n{TERMINAL_NOTE}\n>\n"
                f"> **Cause:** {cause}\n"
                "> **Next step:** cap-ladder.py (com.kipi.cap-ladder, every 2 h) takes this ticket as a cap "
                "when it has no open PR. Each rung gives the drafter one more draft; its last rung ends it.\n")
    if after.strip():
        out += f"\n{after.lstrip()}"
    return out


def one_more_draft(desc: str) -> str:
    """A spent ticket with one draft left, for cap-ladder.py. One, not a fresh three: a rung buys one
    round (ASK-3829). Only this job's mark and its note leave; every other byte stays."""
    if not redraft_state(desc)[1]:
        return desc
    before, _heading, section, after = split_dor_section(desc)
    match = _marker(desc)
    at = before.rstrip().rfind("\n") + 1
    heading = desc[len(before):len(desc) - len(section) - len(after)]
    why = re.search(r"(?m)^> \*\*Never written:\*\* (\d+) of .*? last: (.+)$", section)     # the next draft hears it
    why = f" unwritten={min(int(why[1]), REDRAFT_CAP - 1)}: {why[2].strip()}" if why else ""
    section = re.sub(r"(?m)^> \*\*Redraft cap reached \([^\n]*(?:\n>[^\n]*)*(?:\n|$)", "", section, count=1)
    return (before[:at + match.start()] + f"<!-- kipi-dor: redrafts={REDRAFT_CAP - 1}{why} -->"
            + before[at + match.end():] + heading + section + after)


def needs_scope_label_ids(issue: dict) -> list:
    """The needs-scope label id(s) to remove.

    Sent as `removedLabelIds`, NOT as a full `labelIds` replacement. The first cut
    replaced the whole set from labels read before the `claude` call, which can be
    300s earlier, so any label added in that window was deleted (codex-review
    finding-2). The claim in that version -- that Linear can only express removal
    as a full replacement -- was false: IssueUpdateInput carries addedLabelIds and
    removedLabelIds, confirmed by schema introspection against the live API on
    2026-08-01. removedLabelIds touches one label and cannot clobber a concurrent one.
    """
    return [lab["id"] for lab in issue_labels(issue)
            if lab.get("name") == NEEDS_SCOPE_LABEL and lab.get("id")]


def reread_before_write(ls, issue: dict) -> dict | None:
    """The issue as Linear holds it NOW. None when it could not be read.

    A redraft's description is read during selection and written up to --timeout
    (default 300s) later, with a `claude` call in between. Everything the write
    depends on can move inside that window, and the write was built entirely from
    the pre-call copy (codex round 1, finding 2).

    None is a refusal to write, not an empty issue: writing the stale copy because
    the freshness check itself failed is the exact overwrite the check exists to
    stop, and a skipped redraft costs one slot while a clobbered description is
    gone from a permanent object.
    """
    try:
        return (ls.graphql(ISSUE_WRITE_Q, {"id": issue["identifier"]}) or {}).get("issue")
    except Exception as exc:  # noqa: BLE001 - see the docstring
        print(f"  {issue['identifier']}: could not re-read before write: {str(exc)[:100]}",
              file=sys.stderr)
        return None


def moved_since_selection(selected_desc: str, fresh: dict) -> bool:
    """True when anything this write depends on changed since selection.

    Named for what it checks, not for one cause of it: it began as a
    rival-drafter test and a human editing the DoR by hand trips it too.

    The counter marker is this job's own single-writer token, so it doubles as a
    compare-and-swap version: this job is the only thing that writes it, therefore
    a changed count means a second drafter finished first. A missing needs-scope
    label says the same thing from the other side.

    Deliberately NOT a lock, and deliberately not a counter kept in a shared file.
    Nothing is claimed before the work; the write is simply abandoned if the state
    it was computed against is gone. That is why this does not recreate the
    read-then-write race attempts-ledger.py exists to prevent (sp-626e9452, out of
    scope): a lost update here loses one night's redraft of one issue, which the
    next run redoes, rather than losing an increment nothing will ever redo.

    A HUMAN edit is not a rival writer. It leaves the counter alone, so the redraft
    proceeds and rebuild_description carries the human's new text through -- which
    is the point of rebuilding from the fresh description rather than skipping on
    any change at all.

    HONEST BOUNDARY: this narrows the window from the whole `claude` call to the
    gap between this read and the mutation. It does not close it. Linear's
    issueUpdate takes no expected-version argument, so a true CAS is not available
    to ask for; two drafters colliding inside that gap still resolve last-write-wins.
    """
    fresh_desc = fresh.get("description") or ""
    if NEEDS_SCOPE_LABEL not in label_names(fresh):
        return True
    if redraft_state(fresh_desc) != redraft_state(selected_desc):
        return True
    # THIRD signal, and the one a person actually trips: the DoR section itself
    # changed. The counter and the label are both machine-written, so a human who
    # rewrote the scope by hand during the model call left both untouched and the
    # redraft wrote straight over their words (codex round 4). A hand edit is the
    # most likely edit there is -- someone reading the refusal and fixing it -- so
    # the section body is part of what "unchanged since selection" has to mean.
    return dor_section(fresh_desc) != dor_section(selected_desc)


def update_issue(ls, issue: dict, payload: dict) -> None:
    """The single write chokepoint. Raises when Linear reports success=false.

    Both write paths ignored the response before this (codex-review finding-3): a
    `{"success": false}` was counted as drafted and printed as "redrafted,
    needs-scope dropped" while neither the label removal nor the cap marker had
    landed -- a silent divergence between what the run reported and what the board
    holds. One chokepoint, so the check cannot exist on one path and not the other.
    """
    res = ls.graphql(UPDATE_M, {"id": issue["identifier"], "input": payload})
    if not (((res or {}).get("issueUpdate") or {}).get("success")):
        raise RuntimeError("Linear returned issueUpdate.success=false "
                           "(nothing was written)")


class Skipped(NamedTuple):
    """Why a write was not made, and whether the issue is still queued.

    `still_queued` is the part callers got wrong: a skip was read as "somebody
    else finished it", but a rival redraft the WORKER REFUSED AGAIN still carries
    needs-scope and is back in the queue, not done. Reporting it as completed
    deletes real remaining work from the count (codex round 4).
    """
    reason: str
    still_queued: bool


def apply_write(ls, issue: dict, mode: str, body: str,
                attempt: int = 0, unwritten: str = "") -> Skipped | None:
    """THE path from a drafted body to a description write. Every mode goes here.

    Returns None when the write landed, or a short reason when it was deliberately
    skipped. Raises only on a real transport/refusal failure.

    One function rather than one per mode, because the freshness guard was written
    for the redraft path and the other two paths silently did not have it (codex
    round 2): `terminal` and first-`draft` both built their payload from the
    description read at SELECTION, so an edit made after selection was overwritten
    by text that predated it -- the exact defect just fixed one branch over. Three
    call sites cannot drift apart if there is only one.

    Every mode re-reads first and builds from the CURRENT description. What differs
    per mode is only the applicability check and the payload shape, so those sit
    here side by side where a missing one is visible.
    """
    selected = issue.get("description") or ""
    fresh = reread_before_write(ls, issue)
    if fresh is None:
        raise RuntimeError("could not re-read the issue before writing")
    fresh_desc = fresh.get("description") or ""

    if mode in ("redraft", "uncut"):
        if moved_since_selection(selected, fresh):
            return Skipped(
                "it changed while this attempt was drafting "
                "(rival redraft, label change, or a hand edit)",
                selection_mode(fresh, admitted_started(issue)) is not None)
        # Description and label drop go in ONE mutation on purpose. As two calls,
        # a failure between them leaves a rewritten DoR still wearing needs-scope:
        # the picker keeps ignoring it and the next night spends another capped
        # attempt rewriting work already done.
        #
        # removedLabelIds, not a full labelIds replacement: Linear applies it as a
        # delta against the label set as it stands at write time, so a label added
        # while this redraft was drafting survives. That is the label half of
        # round 1 finding 2, and it needs no version check because the server-side
        # semantics already give the atomicity.
        if mode == "redraft":
            body = _exec_gate().carry_parts(dor_section(fresh_desc), body)
            payload = {"description": rebuild_description(fresh_desc, body, attempt),
                       "removedLabelIds": needs_scope_label_ids(fresh)}
        else:
            payload = {"description": rebuild_description(
                fresh_desc, dor_section(fresh_desc) or NO_SECTION_NOTE, attempt, unwritten=body)}
    elif mode == "terminal":
        # The needs-scope label is deliberately NOT removed: the issue really is
        # unscoped, and dropping it would feed the issue back to a picker that has
        # already refused it REDRAFT_CAP times.
        if moved_since_selection(selected, fresh):
            return Skipped("it changed while this run was working",
                           selection_mode(fresh, admitted_started(issue)) is not None)
        # dor_section, NOT existing_dor: this value is WRITTEN BACK, so the
        # prompt's character budget must not touch it.
        payload = {"description": rebuild_description(
            fresh_desc, dor_section(fresh_desc) or NO_SECTION_NOTE,
            REDRAFT_CAP, terminal=True, cause=body)}
    else:
        # A first draft appends. If the issue gained a DoR since selection then
        # somebody else drafted it, and appending now would give it two.
        if has_dor_section(fresh_desc):
            return Skipped("it gained a Definition of Ready while this "
                           "attempt was drafting",
                           selection_mode(fresh, admitted_started(issue)) is not None)
        if unwritten:
            # Held in one mutation, or it comes back every run as a new first draft.
            found = ls.graphql('query{issueLabels(filter:{name:{eq:"%s"}}){nodes{id}}}' % NEEDS_SCOPE_LABEL, {})
            payload = {"description": rebuild_description(fresh_desc, body, 1, unwritten=unwritten),
                       "addedLabelIds": [found["issueLabels"]["nodes"][0]["id"]]}
        else:
            payload = {"description": fresh_desc.rstrip() + f"\n\n{DOR_HEADING}\n\n{body}\n"}

    update_issue(ls, issue, payload)
    return None


def _is_missing_issue(exc: Exception) -> bool:
    """True when Linear said the issue does not exist, as opposed to being down.
    See MISSING_ISSUE_MARKER for why this is matched on the message."""
    return MISSING_ISSUE_MARKER in str(exc).lower()


def _live_issue(ls, linear_id: str):
    """The permanent failure issue as Linear has it right now, or None if it is
    gone. fetch_remote_state cannot answer this: its query filters on project and
    never selects state, so the dedup key alone says "exists", not "is open".

    A deleted issue and a down Linear both arrive here as an exception; only the
    first returns None. The second is re-raised so the caller holds the failures
    for the next run instead of forking a permanent issue it cannot delete.
    """
    try:
        return (ls.graphql(ISSUE_STATE_Q, {"id": linear_id}) or {}).get("issue")
    except Exception as exc:  # noqa: BLE001 - re-raised unless it is a deletion
        if not _is_missing_issue(exc):
            raise
        print(f"  the recorded failure issue {linear_id} is gone from Linear; "
              f"filing a fresh one", file=sys.stderr)
        return None


def _reopen(ls, team_id: str, linear_id: str) -> bool:
    """Move a closed failure issue back to an open state. False if that failed.

    Swallows its own errors on purpose: a reopen that Linear refuses must still
    leave the failure detail ON the issue and tell the founder the board has
    nothing open, which is strictly more than raising here would achieve.
    """
    try:
        nodes = (((ls.graphql(TEAM_STATES_Q, {"t": team_id}) or {}).get("team") or {})
                 .get("states") or {}).get("nodes") or []
        open_states = [s for s in nodes if s.get("type") in REOPEN_TARGET_TYPES]
        open_states.sort(key=lambda s: (REOPEN_TARGET_TYPES.index(s["type"]),
                                        s.get("position") or 0))
        if not open_states:
            print("  no open workflow state to reopen into", file=sys.stderr)
            return False
        res = ls.graphql(REOPEN_M, {"id": linear_id, "s": open_states[0]["id"]})
        return bool((res.get("issueUpdate") or {}).get("success"))
    except Exception as exc:  # noqa: BLE001 - see the docstring
        print(f"  reopen failed: {str(exc)[:120]}", file=sys.stderr)
        return False


def report_failures(ls, failures: list, carried: int = 0) -> str:
    """Put the failures onto ONE permanent Linear issue, and keep it OPEN.

    Returns "none" | "paused" | "created" | "commented" | "reopened" | "reopen-failed"
    | "unreachable". `carried` is how many of `failures` came from an earlier run
    that could not file them, so the report can say when they actually happened.

    Never raises. This runs in the last breath of a launchd job; a reporter that
    throws would replace a silent failure with a louder one and still tell the
    founder nothing. Every exit path here is a return.
    """
    if not failures:
        return "none"
    # Paused on purpose: no create, comment or reopen, and nothing carried to the
    # next run (the caller only carries "unreachable"). A run of a paused job is a
    # manual one; its failures print to stdout and stop there (ASK-592).
    if _label_paused():
        print(f"  {len(failures)} failure(s) not filed: {LAUNCHD_LABEL} is paused on "
              "purpose (~/.config/kipi/launchd-paused.txt)")
        return "paused"

    detail = "\n".join(f"- {f}" for f in failures)
    header = f"Run {_now()} — {len(failures)} failure(s)"
    if carried:
        header += (f" ({carried} carried from an earlier run that could not reach "
                   f"Linear)")
    try:
        team_id, project, remote_keys = ls.fetch_remote_state(TEAM_KEY, FAILURE_REPO)
        existing = dict(remote_keys).get(FAILURE_KEY) or ls.read_ledger().get(FAILURE_KEY)
        live = _live_issue(ls, existing["linear_id"]) if (
            existing and existing.get("linear_id")) else None

        if live:
            verdict = "commented"
            if (live.get("state") or {}).get("type") in CLOSED_STATE_TYPES:
                verdict = "reopened" if _reopen(ls, team_id, live["id"]) else "reopen-failed"
            ls.graphql(ls.COMMENT_CREATE, {"input": {
                "issueId": live["id"], "body": f"{header}:\n\n{detail}",
            }})
            ident = live.get("identifier") or FAILURE_KEY
            print(f"  reported {len(failures)} failure(s) on {ident} ({verdict})")
            if verdict == "reopen-failed":
                notify(f"linear-dor: {len(failures)} failure(s) noted on {ident}, but it "
                       f"is CLOSED and would not reopen. Nothing is open on the board.")
            return verdict

        payload = {
            "title": FAILURE_TITLE[:250],
            "description": (
                f"{FAILURE_MARKER}\n\n"
                f"`com.kipi.linear-dor` had failures it cannot signal through its exit "
                f"code (it exits 0 by design so launchd does not restart-loop it).\n\n"
                f"{header}:\n\n{detail}\n\n"
                f"Full stderr: `~/.config/kipi/linear-dor.err`. "
                f"Filed by `linear-dor-drafter.py`."
            ),
            "teamId": team_id,
        }
        payload["description"] = _exec_gate().ensure(
            payload["title"], payload["description"], defect=True,
            check_hint="the next com.kipi.linear-dor run (linear-dor-drafter.py) reports 0 failed.")
        if project:
            payload["projectId"] = project["id"]
        node = (ls.graphql(ls.ISSUE_CREATE, {"input": payload})
                # linear-filer-lint-skip: AUTOMATED and currently unmarked. The
                # nightly launchd job files its own run-failure report, machine-
                # authored and nobody asked for it, so this SHOULD attach
                # TRIAGE_LABEL. Captured as sp-1306aca4 rather than changed here.
                .get("issueCreate") or {}).get("issue") or {}
        if not node.get("id"):
            print("  failure report refused by Linear", file=sys.stderr)
            notify(f"linear-dor: Linear refused the failure report; "
                   f"{len(failures)} failure(s) held for the next run.")
            return "unreachable"
        ls.append_ledger([{
            "key": FAILURE_KEY, "kind": "issue", "linear_id": node["id"],
            "identifier": node.get("identifier"), "source": "linear-dor",
        }])
        print(f"  filed {node.get('identifier')} with {len(failures)} failure(s)")
        return "created"
    except Exception as exc:  # noqa: BLE001 - see the never-raise note above
        print(f"  linear unreachable, {len(failures)} failure(s) NOT filed: "
              f"{str(exc)[:120]}", file=sys.stderr)
        notify(f"linear-dor: Linear unreachable, {len(failures)} failure(s) could not "
               f"be filed ({str(exc)[:80]}). Held for the next run.")
        return "unreachable"


def queue_breakdown(total: int, redrives: int) -> str:
    """The ONE phrasing of the lacks-a-DoR / has-a-bad-one split.

    Both status lines call this. They used to phrase the same split themselves,
    and the opening line was corrected while the closing line kept saying the
    remainder "still lack a DoR" (codex round 2, twin of round 1 finding 3).
    Every redrive candidate HAS a Definition of Ready -- having one the worker
    refused is the entire reason it is queued -- so counting it as lacking one
    reports the opposite of the state the run is acting on. A shared formatter
    is what stops one caller from being fixed and the other from drifting.
    """
    return (f"{total - redrives} lacking a Definition of Ready, "
            f"{redrives} {NEEDS_SCOPE_LABEL} redrive (DoR present, being rewritten)")


def _job_effect():
    """job_effect.py beside this file, the one writer of job receipts (ASK-7791)."""
    spec = importlib.util.spec_from_file_location(
        "job_effect", Path(__file__).resolve().parent / "job_effect.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int, default=5, help="issues per run (default 5)")
    ap.add_argument("--apply", action="store_true", help="write to Linear")
    ap.add_argument("--project", help="only this project")
    # ONE NAMED ISSUE (ASK-3824). cap-ladder.py rung 3 re-scopes a capped ticket
    # through this job in the same run that labels it needs-scope, so the ticket
    # is never pickable without a fresh spec and an open PR. Selection rules are
    # unchanged: the issue must still pass selection_mode.
    ap.add_argument("--issue", help="only this issue identifier, e.g. ASK-3824")
    ap.add_argument("--timeout", type=int, default=300, help="seconds per claude call")
    ap.add_argument("--heartbeat", action="store_true",
                    help="report in/done to heartbeat.py (the launchd plist passes this)")
    args = ap.parse_args()

    ls = _linear()
    prior = read_state()
    held = read_pending(prior)
    try:
        tid = ls.graphql('query{teams(filter:{key:{eq:"%s"}}){nodes{id}}}' % TEAM_KEY,
                         {})["teams"]["nodes"][0]["id"]
    except Exception as exc:  # noqa: BLE001
        # Nothing has been attempted, so nothing new is lost -- but the backlog
        # stops draining and the run is a no-op. Leave a heartbeat, keep the
        # held failures, and ping once per outage. See START_UNREACHABLE.
        print(f"linear unreachable: {exc}", file=sys.stderr)
        run_count = (prior.get("down_runs") or 0) + 1 if (
            prior.get("failures_reported") == START_UNREACHABLE) else 1
        write_state(ran_at=_now(), drafted=0, failed=0, carried_in=0,
                    failures_reported=START_UNREACHABLE, down_runs=run_count,
                    pending_failures=held, remaining=None)
        if run_count == 1 or run_count % START_UNREACHABLE_REPING_INTERVALS == 0:
            note = f" {len(held)} earlier failure(s) still unfiled." if held else ""
            notify(f"linear-dor: Linear unreachable at start for {run_count} run(s), "
                   f"the DoR drip is not running.{note} Next ping in "
                   f"{START_UNREACHABLE_REPING_INTERVALS} runs if it stays down.")
        print(f"dor-drafter: SKIPPED, Linear unreachable at start "
              f"(run {run_count}); {len(held)} failure(s) still held")
        if args.heartbeat:
            heartbeat(0, 0, error="linear-unreachable")
        return 0

    todo = fetch_draftable(ls, tid)
    if args.project:
        todo = [i for i in todo
                if ((i.get("project") or {}).get("name") or "") == args.project]

    if args.issue:
        todo = [i for i in todo if i.get("identifier") == args.issue]

    plan = prioritise(todo)
    redrives = sum(1 for mode, _ in plan if mode in ("redraft", "terminal"))
    print(f"dor-drafter {_now()}: {len(todo)} issue(s) queued: "
          f"{queue_breakdown(len(todo), redrives)}")
    batch = plan[: args.limit]
    if not args.apply:
        for mode, i in batch:
            print(f"  would {VERBS[mode]} {i['identifier']}  {i['title'][:66]}")
        print(f"dry run. {len(todo)} remaining; --apply to write {len(batch)}.")
        return 0

    # Collected, not just printed, and each one carries its own cause. draft_one()
    # still writes the reason to stderr; this list is what leaves the machine.
    # done_redrives feeds the CLOSING status line: without it the closing count
    # cannot tell a redrive apart from a first draft and reports the same wrong
    # thing the opening line used to (codex round 2, twin of round 1 finding 3).
    # `elsewhere` is issues a concurrent writer finished first. They are neither
    # drafted by this run nor still queued, and counting them as remaining
    # reported work that no longer exists (codex round 3).
    drafted, failed, done_redrives = 0, [], 0
    stopped = ""
    elsewhere, elsewhere_redrives = 0, 0
    shaped = kept = 0   # plan-shaped titles refused by rule: not planned work (ASK-7791)
    for mode, issue in batch:
        desc = issue.get("description") or ""
        attempt = 0  # bound for every mode; only a redraft carries a real number
        refusal = ""

        # The cap is spent. One write, no model call, and the label stays on.
        if mode == "terminal":
            try:
                skipped = apply_write(ls, issue, "terminal", refusal_reason(ls, issue))
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{issue['identifier']}: terminal write failed: {str(exc)[:120]}")
                continue
            if skipped:
                if not skipped.still_queued:
                    elsewhere += 1
                    elsewhere_redrives += 1
                print(f"  skipped {issue['identifier']}: {skipped.reason}")
                continue
            drafted += 1
            done_redrives += 1
            print(f"  marked terminal {issue['identifier']}  redraft cap "
                  f"{REDRAFT_CAP}/{REDRAFT_CAP} spent")
            continue

        # Two call shapes, not one with a None default. draft_one is a monkeypatch
        # seam for test-linear-dor-failure-reporting.py, which replaces it with a
        # TWO-argument lambda; passing a third positional on the first-draft path
        # breaks that suite with a TypeError. The first-draft call stays exactly
        # the arity it has always been.
        # ASK-6861: the plan verdict reads the title only, so it is judged BEFORE
        # the model call. PR #1093 round 1: judged after, every plan ticket cost a
        # discarded run and landed in `failed`, a failure report nothing clears.
        shape = exec_shape_reason(issue.get("title") or "", "")
        if shape:
            print(f"  not drafted {issue['identifier']}: {shape}; "
                  f"exec-ticket-sweep.py lists it for rewrite")
            shaped += 1
            continue

        if mode == "redraft":
            attempt = redraft_state(desc)[0] + 1
            refusal = refusal_reason(ls, issue)
            for said, why in (("The order maker refuses the present section", order_problem(issue, desc)),
                              ("The drafter refused a draft", (_marker(desc) or [""] * 5)[4])):
                refusal += f"\n{said}: {why}" if why else ""
            body, reason = draft_one(issue, args.timeout, REDRAFT_PROMPT.format(
                attempt=attempt, cap=REDRAFT_CAP, files_rule=FILES_RULE,
                size_rule=SIZE_RULE,
                project=(issue.get("project") or {}).get("name") or "unassigned",
                title=issue.get("title") or "",
                old_dor=existing_dor(desc),
                reason=refusal, route=parts_route(desc, refusal, MAY_NARROW),
            ))
        else:
            body, reason = draft_one(issue, args.timeout)
        if not body and not reason.startswith("draft "):
            failed.append(f"{issue['identifier']}: {reason}")
            if reason.startswith(RUNNER_REFUSED):
                # The machine refused, and it refuses every issue behind this one the
                # same way: stop, and leave the rest queued for the next night.
                stopped = reason
                break
            continue

        problem = reason or parts_problem(desc, body, refusal) or order_problem(  # as it would be written
            issue, rebuild_description(desc, _exec_gate().carry_parts(dor_section(desc), body), attempt))
        if problem:
            failed.append(f"{issue['identifier']}: {problem}, not written")
            print(f"  {issue['identifier']}: {problem}, not written", file=sys.stderr)
            try:
                if mode == "redraft":  # counted, or one ticket costs a model call every night with no end
                    apply_write(ls, issue, "uncut", problem, attempt)
                else:
                    apply_write(ls, issue, "draft", "(no draft accepted yet)", 1, unwritten=problem)
                kept += 1  # a verdict that is on the ticket, not work left undone
            except Exception as exc:  # noqa: BLE001
                print(f"  {issue['identifier']}: update failed: {str(exc)[:120]}", file=sys.stderr)
                failed.append(f"{issue['identifier']}: Linear update failed: {str(exc)[:120]}")
            continue

        try:
            skipped = apply_write(ls, issue, mode, body, attempt)
        except Exception as exc:  # noqa: BLE001
            print(f"  {issue['identifier']}: update failed: {str(exc)[:120]}", file=sys.stderr)
            failed.append(f"{issue['identifier']}: Linear update failed: {str(exc)[:120]}")
            continue
        if skipped:
            # Not a failure: the issue got what it needed, or somebody is working
            # on it. Counting it as drafted would overstate the run, and reporting
            # it as failed would file a noise issue about work that got done.
            # It only leaves the queue if it is actually FINISHED -- a rival
            # redraft the worker refused again still wears needs-scope and is
            # still real remaining work.
            if not skipped.still_queued:
                elsewhere += 1
                if mode == "redraft":
                    elsewhere_redrives += 1
            print(f"  skipped {issue['identifier']}: {skipped.reason}")
            continue
        drafted += 1
        if mode == "redraft":
            done_redrives += 1
            print(f"  redrafted {issue['identifier']} (attempt {attempt}/{REDRAFT_CAP}, "
                  f"{NEEDS_SCOPE_LABEL} dropped)  {issue['title'][:44]}")
        else:
            print(f"  drafted {issue['identifier']}  {issue['title'][:60]}")

    # Anything an earlier night could not file rides along with tonight's, so a
    # clean night still flushes the backlog. `held` was read at the top of the
    # run; read_state()/read_pending() are what give the state file a reader.
    pending = held
    to_report = pending + failed
    reported = report_failures(ls, to_report, carried=len(pending))
    unfiled = to_report if reported == "unreachable" else []

    # One arithmetic for the queue, used by the state file and the status line, so
    # the two cannot disagree about what is left.
    remaining = len(todo) - drafted - elsewhere
    remaining_redrives = redrives - done_redrives - elsewhere_redrives
    write_state(ran_at=_now(), drafted=drafted, failed=len(failed),
                carried_in=len(pending), failures_reported=reported,
                pending_failures=unfiled[-PENDING_CAP:],
                remaining=remaining)
    carried_note = f", {len(pending)} carried in" if pending else ""
    held_note = f", {len(unfiled)} STILL UNFILED" if unfiled else ""
    elsewhere_note = (f", {elsewhere} completed by another writer"
                      if elsewhere else "")
    if stopped:
        elsewhere_note += f"; STOPPED, {stopped}"
    print(f"dor-drafter: drafted {drafted}, {len(failed)} failed ({reported})"
          f"{carried_note}{held_note}{elsewhere_note}, {remaining} still queued: "
          f"{queue_breakdown(remaining, remaining_redrives)}")
    if not args.issue:
        # ASK-7791: planned = the batch minus work another writer finished and titles
        # refused by rule. Not drafted + failed: a run STOPPED by a runner refusal
        # leaves the rest of the batch unattempted, and that is the "did far less
        # than planned" shape the heartbeat's in/done pair cannot see.
        planned = len(batch) - elsewhere - shaped
        _job_effect().record("com.kipi.linear-dor", planned, drafted + kept, planned - drafted - kept)
    if args.heartbeat:
        # in = the runs that reached a verdict. A skip (another writer finished it)
        # is neither work done nor work refused, so it is in neither count.
        heartbeat(drafted + len(failed), drafted, queue=remaining)
    return 0


if __name__ == "__main__":
    sys.exit(main())
