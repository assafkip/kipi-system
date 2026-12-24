#!/usr/bin/env python3
"""pr-owner.py -- every open PR in a fleet repo gets an owner, whatever its branch (ASK-3962).

Usage:
  python3 q-system/.q-system/scripts/pr-owner.py [--apply] [--skip <owner/repo#n | repo#n>]...

Dry by default: it prints what it would do and writes nothing, not even its state
file. --apply acts. Hourly as com.kipi.pr-owner, from its own pinned checkout
(job-checkouts.json, kipi-job-pinned.sh).

WHY IT EXISTS. The dead-end audit of 2026-11-08 (~/.config/kipi/handoffs/
2026-11-08-dead-end-audit.md, rows 25, 46 and 54) found open PRs nothing moved:
  * ci-redrive.py and review-redrive.py select `sana` branches only, and
    linear-worker.sh wip_release counts only `sana/` heads (OWN_PREFIX), so a fix/
    or human-shaped PR was never selected. kipi-system #526 (fix/) sat open from
    2026-10-07.
  * wip_release moves a PR only when a repo holds 5 open sana/ PRs. No target repo
    held more than 3, so brag #2 (since 10-24) and acme #8 (since 11-01) sat
    under the ceiling with no mover in either system (audit C3).
This job is their consumer: terminal-states.json ticket_states `open-pr` names it
as the by-age exit, and test-fleet-liveness.py holds the row to this file.

WHY A JOB OF ITS OWN, NOT INSIDE wip_release. linear-worker.sh and kipi-dispatch.sh
are edited by live lanes (#651, #655, #656 on 2026-11-08). One agent per file
(iteration-speed.md rule 7), so this reads those files and never edits them.

WHICH REPOS. The dispatcher's own set: fleet_candidates() and
dispatch_targets_default() are cut out of kipi-dispatch.sh and run here, the way
rearm-degraded-approvals.sh does it. A second copy of "dispatch-enabled" is the
drift this repo keeps paying for, so there is no copy of the rule in this file.
Then, per repo: a `.kipi-no-dispatch` file skips it (repo-preflight.sh's kill
switch), and the archived engagement (RULE-2026-10-23-B) is asked of the founder's
hook ps-archive-deny.sh before anything reads the repo. A missing hook refuses the
run. Client repos are in (RULE-2026-10-30-A).

A PR IS OWNED BY WHAT IS LIVE ON IT NOW, NOT BY ITS AGE (founder, 2026-12-23: "we
can't have PRs with no owners"). Until that day a PR under 48 hours "belonged to
whatever opened it", and 18 of 32 open PRs read "young" while their opener was a run
that had ended. lane_on() reads the live records instead: a lane marker, a worker
claim, a running converge, a running review. One of them: no write at all, at any age.
None of them: the PR's next move (merge, update, review, restack, rework, a fork's
alert) runs now. The 48 hours of age, the 12 hours of quiet and the 24 hour started
window stand in front of a CLOSE only, unchanged, and an early rework does not make
its close come sooner (the strike, in decide_pr()). A PR whose only move is a close
that is not due yet has NO OWNER: its line says so, the run fails, and one alert is
filed per head. Every line names who owns the PR and what happens next, owner_line().

WHAT IT DOES TO ONE PR, decide() below:
  * a lessons PR whose every ledger entry is already on its base: close as
    superseded. Decided by content, the way the 4 weekly batches (#515, #518, #536,
    #539) were measured and closed on 2026-11-08, not by age or branch name.
  * kipi/reviewer-approved green, our read of CI green (or no workflow file on
    the base, logged as that and never as CI green), and GitHub says mergeable
    and CLEAN, HAS_HOOKS or UNSTABLE: `gh pr merge --auto --squash <n>`, run from the
    repo's own checkout: the shape automerge_arm in pr-verdict-lib.sh runs, and
    the shape merge-bypass-gate.py permits, asked of that gate first. On those
    three states gh merges at once (gh 2.103.2, isImmediatelyMergeable). UNSTABLE is allowed ONLY because our read of CI
    must be green first: round 1 of PR #659 caught a merge on UNSTABLE with CI red,
    and round 2 caught the over-fix, where dropping UNSTABLE sent an approved PR
    whose only non-green status was the advisory kipi/codex-approved to rework
    and then close. The CI read is the guard; GitHub's merge state is not.
  * approved, CI green and conflict-free, but BEHIND its base: `gh pr
    update-branch`, asked again each run until GitHub moves the head (BEHIND IS
    UPDATED, NOT CLOSED, in decide()).
  * CI green and never reviewed: `kipi review <n> --repo <path> --post`, at most one
    per run, at most one per head per 48 hours. A review the machine refused (exit 9)
    gives its place back once, so one PR cannot hold the queue for every other PR.
  * red (CI failure, conflict, REQUEST CHANGES or BLOCK or no verdict, review cap,
    draft, approved but not mergeable, no check at a head whose base has workflows):
      - open ticket whose worker branch sana/<id> this is, in a state the worker
        picks: rework. A PR comment, the ticket back to Backlog with "resume
        from branch X at sha Y", the PR left
        open once. Still red at the same head one age (48h) after its ticket
        note lands: close.
      - the same, in a state linear-worker.sh does not pick (Triage): close with
        the resume note, as below. A rework round would wait 48h on nobody.
      - open ticket on any other branch: close, then the same resume note.
      - no ticket, or a closed one: close with a comment.
  * checks still running, or GitHub has not computed mergeability: wait.
  * a kipi-sync/ carry PR in the same repo: no 48h age and no 12h quiet, and never
    closed or reworked. Red files one alert per head (is_sync_pr()).
THE RED TABLE READS THE PR, NEVER OUR OWN WRITES (PR #693, its round-3 RCA). It
reads what GitHub says about the PR, never pr-owner's record of its own writes. A
write of pr-owner's own that fails or does not take (a gh call that errors, an
update-branch GitHub accepts while the head stays, a review whose verdict does not
land, a requeue or note Linear does not take) is environmental,
.claude/rules/self-healing-retry.md rule 5: it says nothing about the PR. So the
run exits 2, one alert per PR, head and failed write goes to slack-notify.sh
(HELD IS NOT RED, at held_alert()), and pr-owner never closes a PR because its own write failed.
Asked again on a later run: a gh write, an update-branch, a review (after 48h),
and a rework's note until it lands. Not asked again, so its alert is the record:
a requeue that failed while its note landed (TWO WRITES, TWO RESULTS, at
ticket_note()), and the note after a close, since a closed PR leaves the open
list; that alert names the ticket and carries the resume line.
A close never deletes the branch. Reopening the PR undoes it: a PR open at the
head pr-owner closed it at gets no close, rework comment or ticket move until a new push
(state["closed"], undone()). It is still merged or reviewed, and a red one is
linear-worker.sh's own rework offer, which needs no word from this job.
The close comment says "Reopen this PR within 30 days to undo", and the ticket
note says "reopen the PR within 30 days to undo": after that the record is pruned
(THE STATE FILE STAYS BOUNDED, at prune_state()).

A FORK IS NEVER ACTED ON (PR #659 round 1, major). On a public repo the branch
name and the title are strings the PR's author chose, and both bind a PR to a
ticket here. A stranger's PR on `sana/ask-2540` would have moved a live lane's
ticket to Backlog 48 hours later. So provenance is read before any ticket is,
through ci-redrive.py's head_provenance (the rule review-redrive.py imports too),
and a fork or an unstated head gets `outside`: no read of Linear, no comment, no
close. Its alert goes out on the first run that sees it (the 48h wait it had is gone
with the age rule, 2026-12-23). Its next actor is the
alert lane: --apply files one alert per PR through slack-notify.sh (a Linear
ticket for Sana, which linear-alert-triage.py takes nightly), and never a second
for the same PR (PR #659 round 2: a line in pr-owner.log alone is read by nothing).
The alert is recorded only when the sink's own line names a ticket (round 3,
major): see outside_alert() for why exit 0 is not that proof.

A PR THE CAP LADDER OWNS IS YIELDED (ASK-3824). cap-ladder.py (com.kipi.cap-ladder,
every 2h, PR #662) is the one consumer of every cap: a capout, 3 attempts, a
paged conflict, an escalated review, a review round cap. Two writers on one PR
is how it gets reworked by one job while the other splits its ticket. So any PR
its ladder_owns() claims gets `ladder`, nothing else. Before PR #662 is in this
checkout, pr-owner yields every PR the ladder COULD own (see ladder_check).
ONE EXCEPTION (2026-12-23). After a rung the ladder waits for a new
commit on the PR and names pr-owner or the worker; pr-owner yielded to the ladder; and
the worker held the ticket because its PR was open. #1432, #1452, #1514 and chief #856
sat in that ring. When the ladder's own record says it is done with this head
(ladder_waits()), pr-owner puts the ticket of a plain sana/<id> branch back in the
worker's queue (capped()). Where the worker cannot take it (a suffix branch, a closed
ticket, three requeues with no commit) no script can write the commit the ladder waits
for, so the PR closes at the usual clocks, branch kept, and an open ticket gets the
resume note.

EVERY OPEN PR NAMES A SCRIPT AND ITS NEXT MOVE (founder, 2026-12-23: "We can't have PRs
with no owners"). The one line that says NOBODY is another person's PR from a fork: its
branch is not ours to push, merge or close. Exit 4 says at least one is open.

A LIVE LANE IS NEVER CLOSED OR REWORKED. A lane marker or a live worker claim holds its
PR (lane_on()). So does a ticket somebody moved to In Progress by hand inside
linear-sync.py's STARTED_STALE_HOURS window, with no marker: the orchestrator does that,
and a lane reworking an old PR can go hours before its first push (ASK-3826 trap 1).
That start owns the PR until the window ends, and the line prints when
(hand_start_until()). The fleet's own start is not a hand start: its claim is the record,
and a run that ended leaves the PR to this job.

ONE WRITER. The state file ~/.local/state/kipi/pr-owner/state.json (strikes,
review attempts, closes, fork alerts, updates and held alerts, per PR and head) is written only here, under a lock, as a temp
file plus rename. Linear writes go through linear-sync.py requeue and progress,
the same two writers wip_release uses, and a fork's one alert and a held PR's one
alert go through slack-notify.sh to alert-to-linear.py.

CHIEF'S dev/ PRS ARE OWNED HERE. LGTM is retired (ASK-5258, 2026-12-16): its routine
died with its login, and the chief dev lane's dev/<slug> PRs (opened by the lane, left
for LGTM) had no consumer, so chief PR #217 sat unreviewed from 2026-10-22 to 11-15.
No prefix filter: a dev/ head gets the same review and merge as any other.
test-pr-owner.py test_dev_prefix_pr_in_chief_is_selected holds it.

Exit: 0 clean, 2 a repo could not be read or an action failed, 3 refused, 4 a PR from
outside the fleet is open and nothing else failed, 64 usage.
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPTS = Path(__file__).resolve().parent
# scripts/ -> .q-system/ -> q-system/ -> repo root. KIPI_REPO is the dispatcher's
# own name for the home checkout, so a test points both at one fixture.
ROOT = Path(os.environ.get("KIPI_REPO") or SCRIPTS.parents[2])

# 48 hours: two daily cycles of the worker, converge and both redrives. A PR older
# than that with no mover is what the audit counted. 12 hours of quiet before any
# close: a PR somebody pushed to this morning is somebody's live work.
AGE_S = 48 * 3600
# THE DAY RULE IS GONE EXCEPT WHERE NOTHING ELSE BOUNDS A RERUN (ASK-7759 wave 4). #1373
# allowed one restack per PR per day because a conflicted restack leaves the branch as
# it was, so asking sooner repeats the same merge. #1402 then recorded both heads, and
# "same PR head, same main tip" says that exactly: the day rule only held PRs whose
# heads had already moved (#1048, #1051 and #1060 sat CONFLICTING for a day after the
# union resolver merged, stamped by the code that could not resolve them). What the
# heads cannot answer is an unreadable main tip, so only then the day still bounds it.
RESTACK_EVERY_S = 24 * 3600
# A push the remote refused twice is not asked a third time on a new head: the refusal
# is about the branch (a hook, a protection), not about the merge (ASK-7759 wave 4).
RESTACK_MAX_REFUSED = 2
# How often com.kipi.pr-owner runs (StartInterval in its plist template), so the line
# can say when this job looks again instead of "every hour" (ASK-7759 wave 4, finding d).
PR_OWNER_INTERVAL_S = 3600
# The two other jobs a line can name, from their plists; test-pr-owner-contract.py compares them.
CAP_LADDER_INTERVAL_S = 7200
DISPATCH_INTERVAL_S = 900
# A ticket put back in the queue and left started again with no commit is put back at most
# this often: the worker's own MAX_ATTEMPTS, after which its cap goes to cap-ladder.py.
MAX_REQUEUES = 3
# A review that was asked and left no verdict is asked again after this long, not after AGE_S:
# with nothing live on the PR, two days on a crashed run is two days on nobody.
REVIEW_RETRY_S = 6 * 3600
# GitHub creates a new head's checks some time after the push. Until this long, none is not red.
CHECKS_APPEAR_S = 1800


def restack_next(now: int, pr: dict | None = None) -> str:
    """Who takes a PR whose restack did not land, with a time or a trigger, not a cadence.

    linear-worker.sh gives an approved, conflicting worker PR a rebase round when
    com.kipi.dispatch picks its ticket (MAX_CONFLICT_ROUNDS 2); cap-ladder.py takes it at
    that cap. A lessons PR has neither owner, so its exit is the one lessons-daily.sh
    already reads: the 48h age gate closes it and the sources distill again from main.
    pr-owner itself looks again at its next run and restacks only if a head moved.
    """
    at = datetime.fromtimestamp(now + PR_OWNER_INTERVAL_S, ZoneInfo("America/Los_Angeles"))
    when = f"next: pr-owner looks again at {at.strftime('%Y-%m-%d %H:%M')} PT (com.kipi.pr-owner)"
    if pr is not None and (pr.get("branch") or "").startswith(LESSONS_PREFIX):
        return (f"{when} and restacks a moved PR head or main; the same two heads go to the 48h "
                f"age gate, which closes the PR, and lessons-daily.sh distills its sources again "
                f"from main (ASK-7491)")
    return (f"{when} and restacks only if the PR head or main moved; the trigger for the PR itself is "
            f"linear-worker.sh's rebase round, run when com.kipi.dispatch picks its ticket, at most 2 "
            f"rounds, then cap-ladder.py (com.kipi.cap-ladder) takes the cap")
QUIET_S = 12 * 3600
# 30 days: how long a record outlives its PR's last appearance in an open list.
# The close comment says this number in words; the contract test reads both.
KEEP_DAYS = 30
KEEP_S = KEEP_DAYS * 86400
LIST_LIMIT = 200
PER_PR_MAPS = ("closed", "strikes", "reviews", "outside", "updates", "held", "capped", "reopened")
# EXIT 9 IS THE MACHINE, NOT THE PR. pr-review-agent.sh exits 9 when no review ran
# for a reason of the machine (disk floor, GitHub unreachable, the runner out of
# usage) and says "the next run reviews it". Read as a crash, it was not asked
# again at that head, and 48h later the PR closed as "no verdict landed".
REVIEW_ENV_RC = 9

REVIEWER_CONTEXT = "kipi/reviewer-approved"
LEDGER = "lesson-candidates/.processed.json"
OWN_PREFIX = "sana/"
# The board's only team (audit 2026-11-08: 2382 open ASK issues). A prefix list,
# not "any WORD-123": lessons/weekly-2026-10-19 would read as WEEKLY-2026.
TEAM_KEYS = ("ASK",)
AGENT = "pr-owner"

GREEN_RUN = {"SUCCESS", "NEUTRAL", "SKIPPED"}
RUNNING_STATUS = {"PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED"}
MERGE_READY = {"CLEAN", "HAS_HOOKS", "UNSTABLE"}


def now_s() -> int:
    # A test sets the clock; the job never does.
    return int(os.environ.get("KIPI_PR_OWNER_NOW") or datetime.now(timezone.utc).timestamp())


def state_path() -> Path:
    return Path(os.environ.get("KIPI_PR_OWNER_STATE")
                or Path.home() / ".local" / "state" / "kipi" / "pr-owner" / "state.json")


def worker_state_dir() -> Path:
    # The worker's KIPI_STATE_DIR: its worktrees/ (claims) and pr-reviews/ live there.
    return Path(os.environ.get("KIPI_STATE_DIR") or Path.home() / ".config" / "kipi")


def iso_s(text) -> int | None:
    try:
        return int(datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=timezone.utc).timestamp())
    except (TypeError, ValueError):
        return None


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hours(sec: int) -> str:
    return f"{sec / 3600:.1f}h"


# ---------------------------------------------------------------- side effects
# Every subprocess goes through run(), so a test swaps one function and sees every
# command this job would send.

def run(argv, timeout=120, env=None, cwd=None):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                           env=env, cwd=cwd, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s"
    except OSError as exc:
        return 127, "", str(exc)


# A restack that did not land is not a restack in the run's summary. Each has a
# consumer named on its line, so none is a failed write of ours (no alert):
# conflicted (the merge needs a hand), refused (the remote rejected the push, ASK-7759
# wave 4 finding a), skipped (neither head moved, or main's tip was unreadable).
RESTACK_APART = ("conflicted", "refused", "skipped")


def recount(counts: dict, action: str, ok: bool, write: str) -> None:
    """Moves a restack that did not land from "restack" to "restack-<why>"."""
    if action == "restack" and ok and write in RESTACK_APART:
        counts["restack"] -= 1
        counts[f"restack-{write}"] = counts.get(f"restack-{write}", 0) + 1


def restack_refusal(log: Path, n: str) -> str:
    """pr-restack.py's own reason for PR n under "=== failed ===", or "" (not printed)."""
    try:
        lines = log.read_text(errors="replace").splitlines()
    except OSError:
        return ""
    if "=== failed ===" not in lines:
        return ""
    for line in lines[lines.index("=== failed ===") + 1:]:
        if not line.strip() or line.startswith("==="):
            break
        if re.match(rf"\s*#{re.escape(str(n))}\b", line):
            return " ".join(line.split())[:240]
    return ""


def remote_tip(path, branch: str) -> str:
    """origin's tip of `branch`, read without a fetch; "" when it cannot be read.

    An empty answer never matches a recorded tip, so an unreadable remote restacks
    as before (bounded by RESTACK_EVERY_S, the one place the day rule is left) rather
    than being skipped on a guess.
    """
    if not path or not branch:
        return ""
    rc, out, _ = run(["git", "-C", str(path), "ls-remote", "origin", "refs/heads/" + branch], timeout=60)
    sha = (out.split() or [""])[0] if rc == 0 else ""
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else ""


def run_logged(argv, log: Path, timeout=2700, cwd=None):
    """(rc, tail of the log) for a long child whose output nobody reads live.

    A FILE, NEVER A PIPE. pr-review-agent.sh starts a watchdog
    `( sleep "$secs"; ... ) &` that inherits stdout. run() reads through a pipe
    until EOF, and the sleep holds the pipe open, so the hourly run would sit up
    to 40 minutes after the review was done (found 2026-11-08 by the Sonnet vs
    Opus agent; a stub with a 20s sleep measured 20.0s). A file lets this return
    when the reviewer exits. The verdict is read from GitHub on the next run,
    not from this output.
    """
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as fh:
            rc = subprocess.run(argv, stdout=fh, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, timeout=timeout, cwd=cwd).returncode
    except subprocess.TimeoutExpired:
        rc = 124
    except OSError as exc:
        return 127, str(exc)
    try:
        # ASK-7416: keep complete lines, including the watchdog's timeout reason.
        tail = " ".join(log.read_text(errors="replace").splitlines()[-8:]).strip()
    except OSError:
        tail = ""
    return rc, tail


# THE ONE DOOR FOR A GITHUB WRITE. A close or merge that deletes the branch loses
# the only copy of the work, and the destructive-op hook does not see a gh call
# made from Python. So the refusal lives at the chokepoint, not in each caller.
# The merge gate is asked here too, for the same reason (merge_gate_verdict).
def gh_write(argv, cwd=None, env=None):
    env = gh_env() if env is None else env
    if argv[:2] in (["pr", "close"], ["pr", "merge"]) and ("--delete-branch" in argv or "-d" in argv):
        raise SystemExit("REFUSED: pr-owner never deletes a branch: " + " ".join(argv))
    if argv[:2] == ["pr", "merge"]:
        why = merge_gate_verdict(argv, cwd or os.getcwd())
        if why:
            return 3, "", f"merge-bypass-gate.py refused it: {why}"
        why = spec_gate_verdict(argv, cwd or os.getcwd(), env)
        if why:
            return 3, "", why
    return run(["gh"] + argv, env=env, cwd=cwd)


MERGE_GATE = SCRIPTS / "merge-bypass-gate.py"
SPEC_GATE = SCRIPTS / "spec-merge-gate.py"


def spec_gate_verdict(gh_args, cwd, env) -> str:
    """"" when spec-merge-gate.py allows merging the PR in gh_args, else its refusal.

    ASK-4947: chief #395 merged with its dsse spec still in-progress, and every
    dependent issue was refused by /issue-start until a closeout PR landed. Run
    through run(), like every other child here; a non-zero answer, or a merge with
    no PR number to judge, is no merge.
    """
    n = next((str(a) for a in reversed(gh_args) if str(a).isdigit()), "")
    if not n:
        return "spec-merge-gate.py needs a PR number, and this merge names none"
    rc, out, err = run([sys.executable, str(SPEC_GATE), n, "--dir", str(cwd)], env=env, cwd=cwd)
    if rc == 0:
        return ""
    return " ".join((out or err or "").split())[:300] or f"spec-merge-gate.py exited {rc}"


def gh_env() -> dict:
    # GH_REPO and GH_HOST never reach a gh write or a gh call made from a checkout.
    # Both retarget gh without changing one argument: GH_HOST moves even a `-R`
    # call to another host, and from a checkout GH_REPO outranks the checkout,
    # which is what names the repo there and what the merge gate judges. The gate
    # denies the two as an env prefix; an env inherited by a child is the same
    # retarget, unseen. gh_write() applies this to every write (PR #693 round 2).
    return {k: v for k, v in os.environ.items() if k not in ("GH_REPO", "GH_HOST")}


def merge_gate_verdict(gh_args, cwd) -> str:
    """"" when merge-bypass-gate.py allows `gh <gh_args>` from cwd, else why not.

    ASKED OF THE GATE, NOT HIDDEN FROM IT (PR #659 round 7, minor). The merge was
    `gh pr merge <n> -R <slug> --squash --match-head-commit <sha>`, a shape the
    gate denies (measured 2026-11-09: the real gate denies that exact argv), and
    a gh call from Python reaches no PreToolUse hook, so the fleet's one
    merge gate could not see the one merge it would deny. Now the merge is the
    gate's own shape, and the gate is run on it through its hook contract (stdin
    payload; silent exit 0 allows; a deny line denies). a deny or no answer is no merge:
    a crashed or missing gate is not an allow, the rule archived() keeps for the
    archive hook.
    """
    payload = json.dumps({"tool_name": "Bash", "cwd": str(cwd),
                          "tool_input": {"command": shlex.join(["gh"] + [str(a) for a in gh_args])}})
    try:
        p = subprocess.run([sys.executable, str(MERGE_GATE)], input=payload, capture_output=True,
                           text=True, timeout=30, env=gh_env())
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"the gate could not answer ({exc})"
    tail = " ".join((p.stderr or p.stdout or "").split())[-160:]
    if p.returncode != 0:
        return f"the gate exited {p.returncode} ({tail})"
    if not p.stdout.strip():
        return ""
    try:
        out = (json.loads(p.stdout) or {}).get("hookSpecificOutput") or {}
    except (ValueError, AttributeError):
        return f"the gate printed something outside its contract ({tail})"
    if out.get("permissionDecision") == "deny":
        return " ".join(str(out.get("permissionDecisionReason") or "deny").split())[:240]
    return f"the gate answered neither allow nor deny ({tail})"


def gh_json(argv):
    rc, out, err = run(["gh"] + argv)
    if rc != 0:
        raise RuntimeError(" ".join(err.split())[:200] or f"gh exited {rc}")
    return json.loads(out or "null")


_FLOOR_RE = re.compile(r'^FLOOR_DESC="([^"]+)"', re.M)


def floor_desc() -> str:
    # ONE SOURCE. reviewer-floor.sh posts a red kipi/reviewer-approved on a PR with
    # no review, so "red" alone cannot tell "never reviewed" from "rejected". Its
    # description is the only difference, read from the file that posts it. A copy
    # here would drift, and the drift would close never-reviewed PRs as rejected.
    try:
        m = _FLOOR_RE.search((SCRIPTS / "reviewer-floor.sh").read_text())
    except OSError:
        m = None
    return m.group(1) if m else ""


# ---------------------------------------------------------------- repo set

_CUT = r'''
set -u
say() { printf 'fleet: %s\n' "$*" >&2; }
REPO="$1"; DISPATCH="$REPO/kipi-dispatch.sh"
[ -f "$DISPATCH" ] || { echo "no kipi-dispatch.sh at $DISPATCH" >&2; exit 3; }
for fn in dispatch_targets_default fleet_candidates; do
  body="$(awk -v head="$fn() {" 'index($0, head) == 1 { on = 1 } on { print } on && $0 == "}" { exit }' "$DISPATCH")"
  [ -n "$body" ] || { echo "kipi-dispatch.sh has no $fn()" >&2; exit 3; }
  eval "$body"
done
KIPI_DISPATCH_TARGETS="$(dispatch_targets_default)"
export KIPI_DISPATCH_TARGETS
printf 'targets\t%s\n' "$KIPI_DISPATCH_TARGETS"
fleet_candidates
'''

_SLUG = r'''
. "$1/q-system/.q-system/scripts/repo-slug-lib.sh"
KIPI_SLUG_REGISTRY="$2" KIPI_DISPATCH_TARGETS="$3" slug_for_repo "$4"
'''


def fleet_repos(root: Path = ROOT):
    """[(name, path, remote)], home first, plus the overlay path, from the dispatcher's own code."""
    rc, out, err = run(["bash", "-c", _CUT, "pr-owner-cut", str(root)])
    if rc != 0:
        raise SystemExit(f"REFUSED: the dispatch set could not be read: {' '.join(err.split())[:200]}")
    targets, rows = "", []
    for line in out.splitlines():
        parts = line.split("\t")
        if parts[0] == "targets" and len(parts) == 2:
            targets = parts[1]
        elif len(parts) == 3 and parts[0]:
            rows.append(tuple(parts))
    return rows, targets


SYNC_PREFIX = "kipi-sync/"
# lessons-daily.sh opens auto/lessons-<date>-<sha>, arms auto-merge and asks for a
# review. It is the fleet's own branch too, so an approved conflicting one is
# restacked like the worker's and the updater's, not closed at the age gate.
LESSONS_PREFIX = "auto/lessons-"


def is_sync_pr(pr: dict) -> bool:
    """A skeleton-sync carry PR that kipi-update.sh opened (ASK-7575).

    WHY IT SKIPS THE 48H AGE AND THE 12H QUIET, AND IS NEVER CLOSED HERE. Both gates
    protect whoever opened a PR and still works on it. A carry is opened by a script
    that never comes back to it, so the wait was a wait on nobody. consulting #956 sat
    6 days, got REQUEST CHANGES, and closed as "no ticket named in the branch or
    title"; #1086 then waited the same 48h. Meanwhile consulting's main checkout went
    287 ahead and 130 behind, because the synced files conflict with origin until the
    carry lands. A close helps nothing: the next kipi-update.sh run opens the same PR
    again. That run also rebuilds the head from current main, so it is the next actor
    for a red carry, plus one alert per head when the red is not only a conflict.
    Same repo only: a fork can name its branch kipi-sync/ too."""
    return (pr.get("branch") or "").startswith(SYNC_PREFIX) and pr.get("provenance") == ci_redrive().SAME_REPO


def sync_repos(root: Path, rows: list, targets: str) -> list:
    """[(name, path, "")] for every registry instance the dispatch set leaves out.

    ASK-7790, measured 2026-12-21: open PRs sat in 15 repos and this job read 10.
    The other 6 PRs were all kipi-update.sh's own kipi-sync/<base> PRs (5 to 6
    days old, CLEAN), opened in registry instances that are not dispatch repos,
    so no script ever reviewed or merged them. pr-owner now reads those repos
    too. At first it owned only their kipi-sync PRs, which the fleet itself opened, and every
    other PR there had no mover. Since 2026-12-23 it gets the same table as any fleet PR, without
    the rework round, because linear-worker.sh does not run there. Public registry plus
    the private overlay, the same two files fleet_candidates reads."""
    seen = {os.path.realpath(p) for _, p, _ in rows}
    out = []
    reg = os.environ.get("KIPI_DISPATCH_REGISTRY") or str(root / "instance-registry.json")
    for f in (reg, targets):
        if not f:
            continue
        try:
            data = json.load(open(f))
        except (OSError, ValueError):
            continue
        for e in data.get("instances", []) if isinstance(data, dict) else []:
            p = isinstance(e, dict) and e.get("path")
            if not p or os.path.realpath(p) in seen:
                continue
            seen.add(os.path.realpath(p))
            out.append((e.get("name") or os.path.basename(p), p, ""))
    return out


def slug_for(root: Path, path: str, targets: str) -> str:
    registry = os.environ.get("KIPI_DISPATCH_REGISTRY") or str(root / "instance-registry.json")
    rc, out, _ = run(["bash", "-c", _SLUG, "pr-owner-slug", str(root), registry, targets, path])
    return out.strip() if rc == 0 else ""


def archive_guard() -> Path:
    # HOME is the seam, not a KIPI_* knob: a variable would be a documented way to
    # aim the archive guard at /bin/true (rearm-degraded-approvals.sh, same reason).
    return Path.home() / ".claude" / "hooks" / "ps-archive-deny.sh"


def archived(path: str, label: str) -> bool:
    """True when ps-archive-deny.sh denies a read of this repo.

    A GUARD THAT CANNOT ANSWER IS NOT AN ALLOW (PR #659 contract test). The hook
    allows by exiting 0 with no output and denies by exiting 0 with a deny line,
    so any other exit is no answer. The first cut read only a missing or hung
    guard as a deny; a guard that crashed (jq gone, a syntax error) read as an
    allow, and the run read and closed PRs in what may be the archive, exit 0.
    Now every non-answer raises, and main() leaves the repo unread and exits 2.
    """
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": f"ls {path} {label}"}})
    env = {k: v for k, v in os.environ.items() if k != "ALLOW_PS_ARCHIVE"}
    try:
        p = subprocess.run(["bash", str(archive_guard())], input=payload, capture_output=True,
                           text=True, timeout=30, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"the archive guard could not answer ({exc})") from exc
    if p.returncode != 0:
        raise RuntimeError(f"the archive guard exited {p.returncode} "
                           f"({' '.join((p.stderr or p.stdout).split())[-120:]})")
    return '"permissionDecision":"deny"' in p.stdout.replace(" ", "")


# ---------------------------------------------------------------- reading a PR

PR_FIELDS = ("number,title,url,headRefName,headRefOid,baseRefName,baseRefOid,createdAt,isDraft,"
             "isCrossRepository,mergeable,mergeStateStatus,statusCheckRollup,autoMergeRequest")
# Read per aged PR, never in the list. Measured 2026-11-08, first live dry run:
# `commits` in a 200-PR list traverses the authors connection and GitHub refuses the
# whole query ("requesting up to 1,000,000 possible nodes"), so every repo read as
# unreadable and the run owned nothing.
# mergeable and mergeStateStatus again, because the list answers UNKNOWN for an old
# PR until something asks GitHub to compute it, and a per-PR view is that ask.
# Measured 2026-11-08: #526 read UNKNOWN from the list and MERGEABLE from a view,
# and without this it would have waited forever.
DETAIL_FIELDS = "commits,files,mergeable,mergeStateStatus"


_CI = None


def ci_redrive():
    # IMPORTED, NOT COPIED, as review-redrive.py does it. Which contexts are an
    # engine's verdict slot (is_reviewer_slot) and whether a head is a fork
    # (head_provenance) each cost a defect to get right in ci-redrive.py. The first
    # cut here hardcoded two slot names, so a third engine's slot read as red CI
    # and would have closed a green PR (PR #659 round 1, minor).
    global _CI
    if _CI is None:
        spec = importlib.util.spec_from_file_location("ci_redrive", SCRIPTS / "ci-redrive.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _CI = mod
    return _CI


_AW = None


def approved_waits():
    # ASK-3866: the one "approved at its head and waiting on GitHub" answer, shared with
    # cap-ladder.py and stall-sweep.py, so the three closers cannot disagree about it.
    global _AW
    if _AW is None:
        spec = importlib.util.spec_from_file_location("approved_waits_for_pr_owner", SCRIPTS / "approved_waits.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _AW = mod
    return _AW


def ci_state(rollup) -> tuple[str, list]:
    """("green"|"running"|"red"|"none", names). Engine verdict slots are not CI.

    NO CHECK IS NOT GREEN (PR #659 round 7, minor). An empty or null rollup, or
    one whose every entry is an engine slot, came out "green": every check of none passed.
    So in a repo with no CI the merge gate was one agent review, logged as "CI
    green". "none" makes main() ask whether the base has a workflow file at all.
    """
    red, running, seen = [], [], 0
    for c in rollup or []:
        name = c.get("name") or c.get("context") or "?"
        if ci_redrive().is_reviewer_slot(name):
            continue
        seen += 1
        if c.get("__typename") == "CheckRun" or "conclusion" in c:
            if (c.get("status") or "COMPLETED") != "COMPLETED":
                running.append(name)
            elif (c.get("conclusion") or "") not in GREEN_RUN:
                red.append(f"{name}={c.get('conclusion') or '?'}")
        else:
            st = (c.get("state") or "").upper()
            if st in RUNNING_STATUS:
                running.append(name)
            elif st != "SUCCESS":
                red.append(f"{name}={st or '?'}")
    if red:
        return "red", red
    if running:
        return "running", running
    return ("green", []) if seen else ("none", [])


def no_workflows(slug: str, base: str) -> bool:
    """True when the base branch has no Actions workflow file. Raises RuntimeError when GitHub cannot say.

    Asked for a PR with no check at its head. No workflow file (brag on
    2026-11-09) means the review is the repo's one check by design, and the log
    says exactly that. A workflow file with no check at this head means CI should
    have run and did not, which is red, not a merge.
    """
    rc, out, err = run(["gh", "api", f"repos/{slug}/contents/.github/workflows?ref={urllib.parse.quote(base, safe='')}"])
    if rc != 0:
        if "404" in err or "Not Found" in err:
            return True
        raise RuntimeError(f"workflows on {base}: {' '.join(err.split())[:160]}")
    try:
        items = json.loads(out or "[]")
    except ValueError as exc:
        raise RuntimeError(f"workflows on {base}: not JSON ({exc})") from exc
    if not isinstance(items, list):
        raise RuntimeError(f"workflows on {base}: .github/workflows is not a directory")
    return not any(str((i or {}).get("name") or "").endswith((".yml", ".yaml")) for i in items if isinstance(i, dict))


# ONE SOURCE, the floor_desc() rule. linear-worker.sh picks a ticket in these state
# types and no other (plus a started one it releases), so a rework round promised to any
# other state is a promise to nobody. Read from the worker's own line; a copy here
# would drift the day the worker learns a new state. () when it cannot be read.
WORKER_SH = SCRIPTS / "linear-worker.sh"
_QUEUE_RE = re.compile(r"^QUEUE_STATES = \(([^)]*)\)", re.M)
_QUEUE: dict = {}


def worker_queue_states() -> tuple:
    key = str(WORKER_SH)
    if key not in _QUEUE:
        try:
            m = _QUEUE_RE.search(WORKER_SH.read_text())
        except OSError:
            m = None
        _QUEUE[key] = tuple(re.findall(r'"([a-z_]+)"', m.group(1))) if m else ()
    return _QUEUE[key]


def reviewer_state(statuses, floor: str) -> tuple[str, str]:
    """("unreviewed"|"approved"|"rejected"|"cap"|"pending", description) for the head."""
    mine = [s for s in statuses or [] if s.get("context") == REVIEWER_CONTEXT]
    if not mine:
        return "unreviewed", "no kipi/reviewer-approved status at this head"
    s = mine[0]  # the combined-status API returns the newest per context
    st, desc = (s.get("state") or "").lower(), s.get("description") or ""
    if st == "success":
        return "approved", desc
    if st == "pending":
        # pr-review-agent.sh posts pending for one thing only: its round cap.
        return ("cap", desc) if "cap" in desc.lower() else ("pending", desc)
    if desc == floor:
        return "unreviewed", desc
    return "rejected", desc or st


def ticket_candidates(branch: str, title: str) -> list:
    out = []
    for text in (branch or "", title or ""):
        for key, num in re.findall(r"(?<![A-Za-z0-9])([A-Za-z]{2,10})-(\d{1,6})(?![0-9])", text):
            ident = f"{key.upper()}-{num}"
            if key.upper() in TEAM_KEYS and ident not in out:
                out.append(ident)
    return out


def worker_branch_issue(branch: str) -> str:
    # sana/ask-901 -> ASK-901, linear-worker.sh's rule. A lane branch
    # (sana/ask-901-slug) gives "": the worker commits only onto sana/<id>, so a
    # rework request for a lane PR would land on a branch no PR is on.
    tail = branch[len(OWN_PREFIX):] if branch.startswith(OWN_PREFIX) else ""
    head, _sep, num = tail.partition("-")
    return (head.upper() + "-" + num) if head.isalpha() and num.isdigit() else ""


def ledger_at(slug: str, sha: str) -> dict:
    """The lessons ledger at one commit; {} when the file is not there."""
    rc, out, err = run(["gh", "api", f"repos/{slug}/contents/{LEDGER}?ref={sha}"])
    if rc != 0:
        if "404" in err or "Not Found" in err:
            return {}
        raise RuntimeError(f"ledger at {sha[:8]}: {' '.join(err.split())[:160]}")
    blob = json.loads(out)
    data = json.loads(base64.b64decode(blob.get("content") or "").decode("utf-8") or "{}")
    return data if isinstance(data, dict) else {}


def lessons_verdict(slug: str, pr: dict) -> dict:
    """{"batch": n, "on_base": n} for a PR that changes the lessons ledger.

    The batch is every entry the PR adds or changes against its merge base. It is
    superseded when every one of them is already in the base branch's ledger: main
    consumed those candidates, and merging would publish duplicate lessons.
    """
    cmp = gh_json(["api", f"repos/{slug}/compare/{pr['base']}...{pr['head']}"])
    mb = ((cmp or {}).get("merge_base_commit") or {}).get("sha") or ""
    if not mb:
        raise RuntimeError("no merge base")
    head, at_mb, base = ledger_at(slug, pr["head"]), ledger_at(slug, mb), ledger_at(slug, pr["base"])
    batch = [k for k, v in head.items() if at_mb.get(k) != v]
    return {"batch": len(batch), "on_base": sum(1 for k in batch if k in base)}


def normalize(slug: str, name: str, path: str, raw: dict) -> dict:
    commits = raw.get("commits") or []
    pushed = iso_s((commits[-1] if commits else {}).get("committedDate"))
    ci, ci_names = ci_state(raw.get("statusCheckRollup"))
    return {
        "slug": slug, "repo": name, "path": path,
        "number": int(raw["number"]), "title": raw.get("title") or "", "url": raw.get("url") or "",
        "branch": raw.get("headRefName") or "", "head": raw.get("headRefOid") or "",
        "base": raw.get("baseRefName") or "", "base_tip": raw.get("baseRefOid") or "",
        "created": iso_s(raw.get("createdAt")),
        # The head commit's committer date. A rebase or amend rewrites it, so it is
        # the last push for every way the fleet pushes; an old commit pushed as-is
        # would read older than it is, and the 48h age gate still stands in front.
        "pushed": pushed,
        "draft": bool(raw.get("isDraft")),
        "mergeable": raw.get("mergeable") or "UNKNOWN",
        "merge_state": raw.get("mergeStateStatus") or "UNKNOWN",
        "armed": bool(raw.get("autoMergeRequest")),
        "ci": ci, "ci_names": ci_names,
        "touches_ledger": any((f.get("path") or "") == LEDGER for f in raw.get("files") or []),
        "provenance": ci_redrive().head_provenance(raw),
    }


# ---------------------------------------------------------------- Linear

_LS = None


def linear_sync():
    global _LS
    if _LS is None:
        spec = importlib.util.spec_from_file_location("ls", SCRIPTS / "linear-sync.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _LS = mod
    return _LS


TICKET_Q = "query($id: String!) { issue(id: $id) { id identifier startedAt completedAt state { name type } } }"


def read_ticket(ident: str):
    """The ticket, or None when Linear says it does not exist. Raises when Linear cannot answer."""
    ls = linear_sync()
    try:
        node = (ls.graphql(TICKET_Q, {"id": ident}) or {}).get("issue") or {}
    except ls.LinearAPIError as exc:
        if ls._ENTITY_NOT_FOUND_RE.search(str(exc)):
            return None
        raise
    if not node.get("id"):
        return None
    st = node.get("state") or {}
    claim, answered = "", False
    if st.get("type") == "started":
        name, where = node.get("identifier") or ident, str(worker_state_dir())
        claim = ls.live_claim(os.path.join(where, "worktrees"), name)
        began, at = ls._parse_stamp(node.get("startedAt")), datetime.fromtimestamp(now_s(), timezone.utc)
        answered = bool(ls.fleet_started(where, name, began) or ls.lane_ended(name, began, at))
    return {"id": node.get("identifier") or ident, "state_type": st.get("type") or "",
            "state_name": st.get("name") or "", "started": iso_s((node.get("startedAt") or "")[:19] + "Z"),
            "claim": claim, "lane_hours": ls.STARTED_STALE_HOURS, "start_answered": answered,
            "done_at": iso_s(node["completedAt"][:19] + "Z") if node.get("completedAt") else None}


def hand_start_until(ticket: dict | None) -> int:
    """When a hand start stops owning the ticket's PR; 0 when the start is not a hand's.

    OWNERSHIP, NOT AGE (PR #1535, second seat on round 3). This window sat on the flag that
    turns the age clocks off, so a rework requeued a ticket a person had started 2h ago.
    "start_answered" is linear-sync.py's own evidence that the start was the fleet's, or that
    the lane behind it ended. Without it the window holds: a wait is cheaper than two writers."""
    if not ticket or ticket["state_type"] != "started" or not ticket.get("started") or ticket.get("start_answered"):
        return 0
    return ticket["started"] + ticket["lane_hours"] * 3600


def hand_started(ticket: dict, why: str, now: int) -> dict | None:
    """The wait a hand start puts on a rework, a close or an update-branch of its PR.

    NOT ON A REVIEW OR A MERGE (PR #1535, second seat at bd220b69). Those two push nothing
    onto that lane's branch and undo none of its work: the merge asks for an approval at this
    very head and green CI, as auto-merge does. Held here, a finished PR would wait up to 24h
    on nobody. A lane that is not finished says so with a draft or a lane mark, and
    lane_on() then stands in front of both.
    """
    until = hand_start_until(ticket)
    if until <= now:
        return None
    return {"action": "wait", "ticket": ticket, "owner": f"whoever moved {ticket['id']} to In Progress",
            "next": f"it is theirs until {by_pt(until)}, then pr-owner decides the PR again at its next run, by {by_pt(until + PR_OWNER_INTERVAL_S)}",
            "reason": f"{why}, but {ticket['id']} started {hours(now - ticket['started'])} ago with no lane mark, "
                      f"inside the {ticket['lane_hours']}h lane window"}


def resolve_ticket(pr: dict, load):
    """(ticket or None, error). The first candidate Linear knows wins."""
    for ident in ticket_candidates(pr["branch"], pr["title"]):
        try:
            t = load(ident)
        except Exception as exc:  # could not look is not "there is none"
            return None, f"Linear could not answer for {ident} ({str(exc)[:100]})"
        if t:
            return t, ""
    return None, ""


# ---------------------------------------------------------------- an approved PR GitHub will not merge

VERDICT_LIB = SCRIPTS / "pr-verdict-lib.sh"
_GATE_SH = r'''
. "$1" >/dev/null 2>&1 || exit 99
rework_gate "APPROVE" "$2"
'''
_GATE_RC: dict = {}


def approved_gate(merge_state: str) -> int:
    """pr-verdict-lib.sh rework_gate on an approval: 10 terminal, 30 a rebase round, else unknown.

    ASKED, NOT COPIED (PR #659 round 5, major). This file's own table sent an
    approved, green PR that GitHub calls BLOCKED or UNKNOWN to rework and then
    close. rework_gate is the repo's one reader of that field, and it calls both
    terminal: BLOCKED is branch protection a rebase cannot fix, UNKNOWN is GitHub
    still computing. Rounds 1 and 2 moved one constant of this table twice; the
    RCA's lesson is to ask the other side's code, so this runs it. A local read
    with no side effect, so it calls subprocess directly, like archived(), and a
    test drives the real lib.
    """
    key = (str(VERDICT_LIB), merge_state)
    if key not in _GATE_RC:
        try:
            _GATE_RC[key] = subprocess.run(["bash", "-c", _GATE_SH, "pr-owner-gate", str(VERDICT_LIB), merge_state],
                                           capture_output=True, text=True, timeout=30,
                                           stdin=subprocess.DEVNULL).returncode
        except (OSError, subprocess.TimeoutExpired):
            _GATE_RC[key] = 99
    return _GATE_RC[key]


# ---------------------------------------------------------------- the cap ladder

# Read by path from THIS checkout. The job runs from its own pinned tree
# (job-checkouts.json), so this is the ladder that tree carries. A test points it
# at a temp copy.
CAP_LADDER = SCRIPTS / "cap-ladder.py"
_LADDER_MODS: dict = {}


def ladder_check(pr: dict, state_dir: str | None = None) -> str:
    """"" when cap-ladder.py does not own this PR, else why pr-owner yields it.

    ASKED, NOT COPIED. ladder_owns() (cap-ladder.py, PR #662) answers from the
    same cap_sigs() the ladder itself acts on, so the two jobs cannot disagree
    about who owns a capped PR. A copy here is the second writer it prevents.
    Raises RuntimeError when the file is there and cannot answer: main() holds
    the PR, because "could not ask" is not "the ladder does not own it".
    """
    sd = state_dir or str(worker_state_dir())
    if not CAP_LADDER.is_file():
        return _ladder_absent(pr, sd)
    try:
        mod = _LADDER_MODS.get(str(CAP_LADDER))
        if mod is None:
            spec = importlib.util.spec_from_file_location("cap_ladder", CAP_LADDER)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _LADDER_MODS[str(CAP_LADDER)] = mod
        # Title and head too (ASK-5788): a capped PR on a branch with no ASK id is
        # the ladder's by its title, and an approval of the current head is no cap.
        return mod.ladder_owns(pr["slug"], int(pr["number"]), pr["branch"], sd,
                               title=pr.get("title") or "", head=pr.get("head") or None) or ""
    except Exception as exc:
        raise RuntimeError(f"cap-ladder.py could not answer ({type(exc).__name__}: {exc})") from exc


def _ladder_absent(pr: dict, sd: str) -> str:
    """PR #662 is not in this checkout: yield every PR the ladder COULD own.

    A superset of ladder_owns(), on purpose: a review-cap marker for this PR, or
    any worker-attempts record for the ticket of a sana/ask-N branch (lane
    branches too). Yielding too much costs a few PRs one more day with the
    mover they have today. Yielding too little puts two writers on one PR the
    morning #662 merges. Once cap-ladder.py is in the pinned tree this path is
    dead, and ladder_owns() answers instead.
    """
    name = f".round-cap-{pr['slug'].replace('/', '_')}-pr-{pr['number']}"
    reviews = Path(sd) / "pr-reviews"
    why = "cap-ladder.py is not in this checkout yet (PR #662, ASK-3824), and "
    if (reviews / name).exists() or (reviews / "codex" / name).exists():
        return why + "this PR has a review-cap marker; yielded until it lands"
    m = re.match(r"^sana/(ask-\d+)", pr.get("branch") or "", re.I)
    if not m:
        return ""
    ident = m.group(1).upper()
    try:
        ledger = json.loads((Path(sd) / "linear-worker-attempts.json").read_text())
    except FileNotFoundError:
        return ""
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"the worker attempts ledger is unreadable ({exc})") from exc
    if isinstance(ledger, dict) and ledger.get(ident):
        return why + f"{ident} has a worker-attempts record; yielded until it lands"
    return ""


# ---------------------------------------------------------------- the fork alert

_SINK = None
_REF_LETTERS = str.maketrans("0123456789abcdef", "ghijklmnopqrstuv")


def alert_sink():
    # The sink's own _FILED_LINE, imported, so "the line names a ticket" means
    # what alert-to-linear.py prints, not what this file believes it prints.
    global _SINK
    if _SINK is None:
        spec = importlib.util.spec_from_file_location("alert_to_linear", SCRIPTS / "alert-to-linear.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _SINK = mod
    return _SINK


def alert_ref(key: str) -> str:
    r"""This PR's identity in a word alert-to-linear.py's fingerprint keeps.

    PR #659 round 3, major. The sink dedups on the SHAPE of a message: it strips
    every `\S*/\S*` (the slug, the URL), every digit (the PR number) and every
    7+ hex run. So "brag PR #2" and "kipi-system PR #526" were one fingerprint:
    the second fork PR became a counted repeat on the first one's ticket, and no
    Linear object ever named it. pr-review-agent.sh met the same wall at PR #501
    and spells the PR number in letters (a-j). That carries no repo, and a-f
    letters can still read as hex, so this hashes the whole key and spells the
    hash in g-v: letters only, never hex, one word, distinct per PR, the same
    word every run for one PR so a retry repeats on that PR's own ticket.
    """
    return "ref" + hashlib.sha256(key.encode()).hexdigest()[:16].translate(_REF_LETTERS)


def outside_alert(pr: dict, reason: str) -> str:
    key = f"{pr['slug']}#{pr['number']}"
    return (f"pr-owner: {pr['slug']} PR #{pr['number']} ({pr['url']}) is outside the fleet ({reason}). "
            f"pr-owner never acts on it. Decide: review, merge or close it, then record why on the PR. "
            f"Dedup key {alert_ref(key)}.")


def filed_ticket(out: str) -> str:
    """The ticket the sink names for THIS alert, or "".

    EXIT 0 IS NOT A RECORD (PR #659 round 3, major). slack-notify.sh exits 0 for
    a new ticket, a counted repeat, a noise suppression, a sustained-rule
    deferral and a test capture. Only the first two name a ticket. The alert's
    own line is the first stdout line (file_and_drain prints it before any retry
    line), so a drained retry's "filed ASK-n" is never read as this one's.
    """
    # ticket_named, not _FILED_LINE: an alert over the intake budget lands on
    # the digest ticket, and that is the ticket to record (ASK-3948). With the
    # narrower regex a digested alert named nothing, so its next run re-asked.
    for line in (out or "").splitlines():
        if line.startswith("alert-to-linear: "):
            return alert_sink().ticket_named(line[len("alert-to-linear: "):])
    return ""


def held_text(pr: dict, d: dict, what: str, write: str) -> str:
    # The resume line rides in the alert because the note after a close is not
    # asked again (a closed PR leaves the open list): this is where it survives.
    key = f"{pr['slug']}#{pr['number']}"
    t = d.get("ticket")
    if write == "sync-red":
        return (f"pr-owner: {pr['slug']} PR #{pr['number']} ({pr['url']}) at {pr['head'][:8]}: {d['reason']}. "
                f"The synced files are the skeleton's, so fix what is red in kipi-system; the next "
                f"kipi-update.sh run then carries it here and pr-owner reviews the new head within the hour. "
                f"PR left open. Dedup key {alert_ref(key)}.")
    if write == "review-signal":
        return (f"pr-owner: {pr['slug']} PR #{pr['number']} ({pr['url']}) at {pr['head'][:8]}, "
                f"decision {d['action']}: {what}. Why it was asked: {d['reason']}. "
                f"PR left open. Inspect the review log for timeout expiry or an external signal; "
                f"then record why on this ticket. Dedup key {alert_ref(key)}.")
    return (f"pr-owner: {pr['slug']} PR #{pr['number']} ({pr['url']}) at {pr['head'][:8]}, decision {d['action']}: "
            f"a write of pr-owner's own did not take ({write}): {what}. Why it was asked: {d['reason']}."
            + (f" Ticket {t['id']}: resume from branch {pr['branch']} at {pr['head'][:8]}." if t else "")
            + " pr-owner never closes a PR because its own write failed. "
            f"Decide what fixes the cause (the GitHub token or its scope, Linear, the reviewer), "
            f"then record why on this ticket. Dedup key {alert_ref(key)}.")


def held_alert(pr: dict, d: dict, what: str, write: str, state: dict, now: int) -> str:
    """File one alert per PR, head and failed write for a write of ours that did not take; say what happened.

    HELD IS NOT RED (PR #693 round 4). A held PR's exit 2 alone is read by
    launchd-health-check.py, which keys one Linear issue per job, so a second
    held PR deduped into the first one's issue unseen (round 2's finding). So
    each held PR gets its own alert: slack-notify.sh, which alert-to-linear.py
    turns into a Sana ticket that linear-alert-triage.py takes nightly. A 403
    for 24 hours is one alert, not 24, because a filed alert is recorded per
    head; it is recorded only when the sink's line names a ticket (filed_ticket()),
    so a sink that did not file is asked again at the next failure.

    ONE ALERT PER FAILED WRITE (PR #693 round 4, minor). The record was keyed on
    the PR and head, so a review that crashed and then a rework comment that failed
    at one head filed one alert between them, and Sana's ticket named the first.
    Now the key is the action and the write that did not take: a second, different
    failure at that head files its own, and the same failure asked again files none.
    "filed" holds the few action/write pairs of the current head; a new head starts it empty.
    """
    key = f"{pr['slug']}#{pr['number']}"
    tag = f"{d['action']}/{write or '?'}"
    if alert_filed(pr, state, tag):
        return f"its alert {alert_filed(pr, state, tag)} is filed for this write ({write}) at this head already"
    rec = (state.get("held") or {}).get(key) or {}
    filed = dict(rec.get("filed") or {}) if rec.get("head") == pr["head"] else {}
    notify = os.environ.get("KIPI_NOTIFY") or str(SCRIPTS / "slack-notify.sh")
    rc, out, err = run(["bash", notify, held_text(pr, d, what, write)])
    ident = filed_ticket(out) if rc == 0 else ""
    if not ident:
        return (f"its alert did not file ({' '.join((err or out).split())[-160:]}); "
                f"not recorded, the next failure asks again")
    filed[tag] = ident
    state.setdefault("held", {})[key] = {"head": pr["head"], "at": now, "action": d["action"], "ticket": ident,
                                         "filed": filed}
    save_state(state_path(), state)
    return f"alert filed on {ident} (one alert per PR, head and failed write)"


# ---------------------------------------------------------------- who owns it now

_RR = None


def review_redrive():
    # Imported for reviewer_live(), the one answer to "is a review of this PR running".
    global _RR
    if _RR is None:
        spec = importlib.util.spec_from_file_location("review_redrive", SCRIPTS / "review-redrive.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _RR = mod
    return _RR


def lanes_on_pr(pr: dict) -> list:
    """Ticket ids whose lane marker names THIS PR in its "pr" field.

    A lessons PR (auto/lessons-*) names no ticket, so a lane on it is visible only here.
    A bare number is read only for such a PR: numbers repeat across repos."""
    base = Path(os.environ.get("KIPI_LANES_DIR") or Path.home() / ".config" / "kipi" / "lanes")
    wanted = {f"{pr['slug']}#{pr['number']}", f"{pr['slug'].split('/')[-1]}#{pr['number']}"}
    if not ticket_candidates(pr["branch"], pr["title"]):
        wanted.add(str(pr["number"]))
    out = []
    for f in sorted(base.glob("*.json")) if base.is_dir() else []:
        try:
            rec = json.loads(f.read_text())
        except (OSError, ValueError):
            continue   # its own ticket's PR still reads it, as unreadable and so live
        # Two agents can hold one ticket, each with its own PR.
        if isinstance(rec, dict) and any(str(m.get("pr") or "").lstrip("#") in wanted
                                         for m in linear_sync()._lane_marks(rec)):
            out.append(f.stem)
    return out


def lane_on(pr: dict) -> str:
    """"" when nothing is live on this PR now, else who is.

    FOUR RECORDS, EACH READ THROUGH ITS OWNER'S CODE: the lane marker and the worker claim
    (linear-sync.py), a running converge (ci-redrive.py), a running review
    (review-redrive.py). A record that cannot be read is somebody, never nobody
    (PR #1489 round 4), and one PR's bad record never ends the run."""
    try:
        ls = linear_sync()
        named = ticket_candidates(pr["branch"], pr["title"])
        for ident in named + [i for i in lanes_on_pr(pr) if i not in named]:
            who = ls.lane_marker(ident)
            if not who and ident in named:
                who = ls.live_claim(str(worker_state_dir() / "worktrees"), ident)
                if not who and ci_redrive().converge_live(ident):
                    who = "a running converge"
            if who:
                return who if ident in who else f"{ident}: {who}"
        return "a running review of this PR" if review_redrive().reviewer_live(pr["number"], pr["slug"]) else ""
    except Exception as exc:  # noqa: BLE001 - unread is not empty
        return f"a lane record that could not be read ({type(exc).__name__}: {str(exc)[:80]})"


def lane_said() -> dict:
    return {"action": "lane", "reason": "it is live on this PR now, so pr-owner writes nothing"}


def ladder_waits(pr: dict) -> bool:
    """True when cap-ladder.py takes no further rung at this PR's head, only at a new commit.

    ITS CLIMB RULE, NOT ITS 20 HOUR MEMORY (PR #1535 round 2, major 2). "handled" ends after
    20 hours and the ladder then climbs again at the same head, unless its last rung or its
    last new-head round was taken at that head: then climb() says "waiting on rework" and
    names pr-owner.py. An attempts cap climbs there too, an approval that moved gets a delta
    review, and a BLOCKED-ON hold has its own sweep, so those stay the ladder's.
    No record, or one that cannot be read, is False: the PR stays with the ladder."""
    mod = _LADDER_MODS.get(str(CAP_LADDER))
    if mod is None:
        return False
    try:
        row = (json.loads(Path(mod.STATE).read_text()) or {}).get(mod.issue_of_pr(pr["branch"], pr["title"])) or {}
        last, n = (row.get("history") or [{}])[-1], pr["number"]
        rung_pr = last.get("pr") == n or str(last.get("new_pr") or "").rstrip("/").endswith(f"/pull/{n}")
        at_head = pr["head"] and pr["head"] in (last.get("head") if rung_pr else "",
                                                last.get("round_head") if last.get("round_pr") == n else "")
        caps = pr["ladder"].split(" holds ")[-1] + ", " + ", ".join(row.get("handled") or [])
        return bool(at_head) and not any(k in caps for k in ("attempts", "approvedmoved", "BLOCKED-ON"))
    except Exception:  # noqa: BLE001
        return False


def ladder_sweeps(pr: dict) -> bool:
    """True when cap-ladder.py's risk sweep enters this PR's repo."""
    mod = _LADDER_MODS.get(str(CAP_LADDER))
    try:
        return mod is not None and any(t.get("slug") == pr["slug"] for t in mod.targets())
    except Exception:  # noqa: BLE001 - not known to sweep it is not an owner
        return False


def evidence(pr: dict, floor: str, no_ci_at: dict | None = None) -> dict:
    """Fill what decide() reads beyond the PR itself. Raises RuntimeError or ValueError when a read fails.

    ONE READER FOR BOTH CALLERS. wait-has-consumer.py asks decide() too; it filled these by
    hand, without "lane", and so kept the age rule this file had dropped (PR #1535 round 2)."""
    cache = {} if no_ci_at is None else no_ci_at
    st = gh_json(["api", f"repos/{pr['slug']}/commits/{pr['head']}/status"])
    pr["reviewer"] = reviewer_state((st or {}).get("statuses"), floor)
    if pr["touches_ledger"]:
        pr["lessons"] = lessons_verdict(pr["slug"], pr)
    if pr["ci"] == "none":
        at = (pr["slug"], pr["base"])
        if at not in cache:
            cache[at] = no_workflows(*at)
        pr["no_ci"] = cache[at]
    pr["ladder"] = ladder_check(pr)
    pr["ladder_waits"] = bool(pr["ladder"]) and ladder_waits(pr)
    pr["risk_swept"] = pr["reviewer"][0] == "pending" and ladder_sweeps(pr)
    pr["lane"] = lane_on(pr)
    return pr


def alert_filed(pr: dict, state: dict, tag: str) -> str:
    """The ticket filed for `tag` (action/write) on this PR at this head, or ''. The one reader of "filed".

    THE TAG IS AN ARGUMENT, NOT A DEFAULT (PR #1535 round 3). This took the first ticket
    in the record, so a crashed review's alert answered for "no owner": no alert was filed,
    the run exited 4, and the watchdog said nothing."""
    rec = (state.get("held") or {}).get(f"{pr['slug']}#{pr['number']}") or {}
    return ((rec.get("filed") or {}).get(tag) or "") if rec.get("head") == pr["head"] else ""


def by_pt(at: int) -> str:
    return datetime.fromtimestamp(at, ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d %H:%M PT")


def owner_line(pr: dict, d: dict, now: int) -> str:
    """"owner: <who>; next: <what, and by when>", for every line of the run.

    "by" is the latest start of the job's next run, from its interval. decide() sets
    "owner" and "next" where the answer is not this job's own next run."""
    again = f"pr-owner reads it again by {by_pt(now + PR_OWNER_INTERVAL_S)}"
    ladder = f"its next run, by {by_pt(now + CAP_LADDER_INTERVAL_S)}"
    worker = f"its next pick with a free slot, first try by {by_pt(now + DISPATCH_INTERVAL_S)}"
    said = {
        "skip": ("whoever passed --skip", "the next run without it decides"),
        "lane": (pr.get("lane") or "a live lane", f"it pushes or ends; {again}"),
        "ladder": ("cap-ladder.py", ladder),
        "queued": ("linear-worker.sh", worker),
        "rework": ("linear-worker.sh", worker),
        "close-requeue": ("linear-worker.sh", worker),
        "outside": ("NOBODY", "one alert: another person's PR, so no script of ours may move it"),
        "outside-filed": ("NOBODY", "its alert is on record: another person's PR, so no script of ours may move it"),
        "sync-red": ("kipi-update.sh", "its next daily run rebuilds the carry"),
    }
    who, nxt = said.get(d["action"], ("pr-owner.py", again))
    if d["action"] in ("merge", "update", "restack", "review", "regate", "close-superseded", "close-comment"):
        nxt = f"{d['action']} in this run; {again} if it stays open"
    return f"owner: {d.get('owner') or who}; next: {d.get('next') or nxt}"


# ---------------------------------------------------------------- the decision

CLOSES = ("close-superseded", "close-requeue", "close-comment")


def rework_since(pr: dict, asked: int) -> int:
    """When the one age a rework gets starts: never before the PR is AGE_S old and QUIET_S quiet."""
    return max(asked, (pr["created"] or asked) + AGE_S, (pr["pushed"] or pr["created"] or asked) + QUIET_S)


def close_due(pr: dict, ticket: dict | None, now: int) -> int:
    """When the clocks in front of a close are up for this PR, if nothing changes."""
    at = max((pr["created"] or now) + AGE_S, (pr["pushed"] or pr["created"] or now) + QUIET_S)
    if ticket and ticket["state_type"] == "started" and ticket.get("started"):
        at = max(at, ticket["started"] + ticket["lane_hours"] * 3600)
    return at


def undone(pr: dict, state: dict) -> bool:
    """True when this PR is open at the head pr-owner closed it at: somebody reopened it."""
    shut = (state.get("closed") or {}).get(f"{pr['slug']}#{pr['number']}") or {}
    return bool(shut.get("head")) and shut["head"] == pr["head"]


def opened_after_done(pr: dict, ticket: dict | None) -> bool:
    """True when this PR was opened after its ticket was closed as Done.

    DONE DOES NOT ALWAYS MEAN THE PR IS LEFT OVER (ASK-3962, 2026-12-23). #1535 was opened for a
    ticket closed long before, and linear-worker.sh closed it in 15 minutes as a lane PR of a Done
    ticket. The order of the two dates tells them apart: opened before Done, the ticket outcome
    landed without this PR and it closes; opened after, it is new work under an old number. Such a
    PR merges when green like any other (chief #886 did), and only a red one that nobody is on
    reopens the ticket, so the worker can take it. Canceled is a deliberate stop and never counts.
    linear-worker.sh newer_than_done() holds the same rule for its own close."""
    done = (ticket or {}).get("done_at") if (ticket or {}).get("state_type") == "completed" else None
    return bool(done and pr.get("created") and pr["created"] > done)


def shut(ticket: dict | None, why: str, **more) -> dict:
    """The close for a PR no commit can reach: its open ticket gets the resume note, else a comment."""
    live = bool(ticket) and ticket["state_type"] not in ("completed", "canceled")
    return {"action": "close-requeue" if live else "close-comment", "ticket": ticket, "reason": why, **more}


def reopened(pr: dict, d: dict, until: int) -> dict:
    """Who takes a reopened PR whose move here would be a rework or a close. Neither is written.

    A REOPEN IS THE UNDO (PR #659 round 6, major): the hourly run closed a reopened PR again
    at the same head. OWNERSHIP, NOT AGE (PR #1535, second seat on round 3): the guard sat on
    the flag that turns the age clocks off, so a red one got a rework comment and a requeue.
    THE WORKER IS ITS OWNER, WITH NO WORD FROM US: it offers a rework of an open sana/<id> PR
    whose ticket is queued, or is started with nothing live (linear-worker.sh, held_only_by).
    A capped one it leaves to the ladder, and it has no way onto any other branch.
    THE UNDO LASTS ONE AGE. Whoever reopened it has 48h to push or mark a lane. With neither, the
    first answer stands. Until 2026-12-23 it wrote nothing until a new push, a wait on nobody, for good."""
    why = f"{d['reason']}; it was closed at this head and reopened"
    if d["action"] == "rework" and not d.get("capped") and (d.get("ticket") or {}).get("state_type") != "completed":
        return {"action": "queued", "ticket": d.get("ticket"), "reason": f"{why}, and the worker reworks it with no word from pr-owner"}
    return {"action": "reopened", "ticket": d.get("ticket"), "reason": f"{why}, so pr-owner writes nothing on it before {by_pt(until)}",
            "next": f"{d['action']} from {by_pt(until)} if no commit and no lane mark comes"}


def lessons_restack_terminal(pr: dict, state: dict) -> bool:
    """A conflicted auto/lessons-* restack at the same two heads is the red table's.

    The lessons ledger has no merge driver, so pr-restack.py's conflict is the normal
    shape, and neither linear-worker.sh nor cap-ladder.py takes this branch. lessons-daily.sh
    holds distilling while its PR is open and exits 1, so repeating an identical merge
    forever is a permanent hold. Once the conflict is recorded at this PR head and base
    tip, decide() falls through to the age gate, which closes it; lessons-daily.sh then
    distills the sources again from main (ASK-7491). A moved base tip is a different
    merge and is retried, and a worker or carry branch keeps its own owner.

    "Base tip" is pr["base_now"], the live origin tip _run reads with remote_tip,
    the same reader act() records into state["restacks"][key]["main"]. gh's
    baseRefOid is a snapshot on the PR record and can lag the real base by hours
    (measured on PR #1424), so comparing it with act()'s live record made this
    False on every run and left the nightly restack loop in place.
    """
    if not (pr.get("branch") or "").startswith(LESSONS_PREFIX):
        return False
    prior = (state.get("restacks") or {}).get(f"{pr['slug']}#{pr['number']}") or {}
    if prior.get("outcome") != "conflicted" or prior.get("head") != pr.get("head"):
        return False
    was, now_tip = prior.get("main") or "", pr.get("base_now") or ""
    if not was:
        return False
    return not now_tip or was == now_tip


def decide(pr: dict, now: int, state: dict, load_ticket, review_left: int, skip=()) -> dict:
    """decide_pr(), with ownership read as evidence once somebody looked (main() sets pr["lane"]).

    THE CLOCKS GUARD CLOSES, NOTHING ELSE (2026-12-23). The table is asked with no clock.
    A move runs now. A close runs only when the same table WITH every clock says close too,
    so no close comes sooner than it did. A close that is not due is this job's own next move,
    said with its date. pr["lane"] None means nobody looked, and then every clock stands as before.
    A guard that says WHOSE the PR is never sits on that flag: undone() here, and
    hand_started() and the claim in the table, stand in front of a rework as of a close.
    """
    looked = pr.get("lane") is not None
    d = decide_pr(pr, now, state, load_ticket, review_left, skip, clocks=not looked)
    if undone(pr, state) and d["action"] in CLOSES + ("rework",):
        seen = (state.get("reopened") or {}).get(f"{pr['slug']}#{pr['number']}") or {}
        until = (seen["at"] if seen.get("head") == pr["head"] else now) + AGE_S
        if now < until:
            return reopened(pr, d, until)
    if not looked or d["action"] not in CLOSES:
        return d
    due = close_due(pr, d.get("ticket"), now)
    # A capped PR reads "ladder" with every clock on, at any age, so its close asks the date.
    if (now >= due if d.get("capped") else
            decide_pr(pr, now, state, load_ticket, review_left, skip)["action"] in CLOSES):
        return d
    return {"action": "wait", "reason": d["reason"], "ticket": d.get("ticket"),
            "next": f"pr-owner closes it, branch kept, from {by_pt(due)} if no commit comes"}


def capped(pr: dict, state: dict, load_ticket, now: int) -> dict:
    """A capped PR the ladder is done with at this head: its ticket goes back to the worker.

    WHERE THE WORKER CANNOT PUSH, IT CLOSES (2026-12-23). The ladder waits for a commit that no
    script can write there, so the PR stood for good. A close keeps the branch and gives an open
    ticket its resume note, which is the one way back to a builder: the worker holds a ticket
    whose PR is open. It comes at the same clocks as every close (decide())."""
    ident = "" if pr.get("no_worker") else worker_branch_issue(pr["branch"])
    why = f"{pr['ladder']}; cap-ladder.py is done at {pr['head'][:8]} and waits for a new commit"
    if not ident:
        ticket, err = resolve_ticket(pr, load_ticket)
        if err:
            return {"action": "hold", "reason": err}
        return shut(ticket, f"{why}; linear-worker.sh cannot push to this branch", capped=True)
    try:
        ticket = load_ticket(ident)
    except Exception as exc:  # noqa: BLE001 - could not look is not "there is none"
        return {"action": "hold", "reason": f"Linear could not answer for {ident} ({str(exc)[:100]})"}
    if not ticket:
        return shut(None, f"{why}; Linear has no {ident}", capped=True)
    if opened_after_done(pr, ticket):
        return {"action": "rework", "capped": True, "ticket": ticket,
                "reason": f"{why}; {ident} is {ticket['state_name']}, and this PR was opened after that"}
    if ticket["state_type"] != "started":
        if ticket["state_type"] in worker_queue_states():
            return {"action": "queued", "ticket": ticket, "reason": f"{why}; {ident} is {ticket['state_name']}, in the worker's queue"}
        return shut(ticket, f"{why}; {ident} is {ticket['state_name']}, which linear-worker.sh does not pick", capped=True)
    held = hand_started(ticket, why, now)
    if held:
        return held
    past = (state.get("capped") or {}).get(f"{pr['slug']}#{pr['number']}") or {}
    if past.get("head") == pr["head"] and past.get("asks", 0) >= MAX_REQUEUES:
        return shut(ticket, f"{why}; {ident} went back to the worker {past['asks']} times at this head and no commit came", capped=True)
    return {"action": "rework", "capped": True, "ticket": ticket, "reason": why}


def decide_pr(pr: dict, now: int, state: dict, load_ticket, review_left: int, skip=(), clocks=True) -> dict:
    """What to do with one open PR. Pure apart from load_ticket, which a test fakes.

    Returns {"action", "reason", "ticket"?, "held"?, "held_write"?}. "held" names a write
    of ours at this head that did not take; main() counts it failed and files its alert.
    "held_write" names that write by the name act() gives its failure, so a review that
    crashed and then gave no verdict is one alert, not two. Actions: skip, young, wait, outside,
    outside-filed, ladder, lane, queued, hold, sync-red, restack, merge, update, review, regate, close-superseded, rework,
    close-requeue, close-comment; decide() adds reopened.

    `clocks` MEANS AGE: with it off, no age holds the PR and every answer names a script and its
    next move. A guard that says somebody has the PR does not read it (the RCA of PR #1535).
    """
    key = f"{pr['slug']}#{pr['number']}"
    if key in skip or f"{pr['slug'].split('/')[-1]}#{pr['number']}" in skip:
        return {"action": "skip", "reason": "named by --skip"}
    if pr.get("lane"):
        return lane_said()
    # APPROVED, ARMED AND CONFLICTING GETS RESTACKED, YOUNG OR NOT (ASK-7759). Such a PR
    # needs one thing, origin/main merged in, and the age gate below made it wait 48h for
    # it: on 2026-12-21 #1306 and #1308 sat CONFLICTING with an APPROVE at the head and
    # auto-merge armed, and pr-restack.py, run by hand, printed "restacked 2, conflicted 0"
    # and both went MERGEABLE. The approval is the verdict record at THIS head, read by the
    # one shared reader. Not a fork, whose branch is never ours to push; not a PR the cap
    # ladder owns. act() never repeats a restack on the same PR head and main tip.
    # ONLY A BRANCH THE FLEET OPENED (ASK-7759 wave 4, finding b). This gate runs before
    # the 48h "whatever opened it still owns it" gate, so without it a same-repo human
    # branch (assaf/site-copy, 3h old, a fleet APPROVE at its head, armed) got a merge
    # pushed onto it inside its owner's 48 hours. Ownership is the branch name, the
    # worker's own rule (OWN_PREFIX, linear-worker.sh), the updater's (SYNC_PREFIX)
    # and the lessons publisher's (LESSONS_PREFIX, lessons-daily.sh):
    # the head ref is set by whoever pushed the branch, while a title or a ticket id in
    # it can be typed onto any PR by anyone who can edit it. A lessons restack that
    # already came back conflicted at these two heads is the exception: nobody else
    # takes that branch, so it falls through to the red table's age-gate close instead
    # of repeating the same unresolvable merge forever (PR #1531 review).
    if (pr.get("armed") and pr["mergeable"] == "CONFLICTING" and not pr["draft"]
            and not pr.get("ladder") and pr.get("provenance") == ci_redrive().SAME_REPO
            and (pr.get("branch") or "").startswith((OWN_PREFIX, SYNC_PREFIX, LESSONS_PREFIX))
            and not lessons_restack_terminal(pr, state)
            and approved_waits().approved_at(
                approved_waits().record(worker_state_dir() / "pr-reviews", pr["slug"], pr["number"]), pr["head"])):
        return {"action": "restack",
                "reason": f"approved at its head {pr['head'][:8]}, auto-merge armed, CONFLICTING with "
                          f"{pr['base'] or 'its base'}; pr-restack.py merges it in, never twice on the same PR head and main tip"}
    # THE GATES COME BEFORE PROVENANCE (PR #659 round 3, minor). They act on
    # nothing and bind no ticket, so a fork reaches them safely, and before this
    # order a fork opened a minute ago was alerted on the next hourly tick.
    age = now - (pr["created"] or now)
    sync = is_sync_pr(pr)
    if clocks and age < AGE_S and not sync:
        return {"action": "young", "reason": f"open {hours(age)}, under the {hours(AGE_S)} age; whatever opened it still owns it"}
    quiet = now - (pr["pushed"] or pr["created"] or now)
    if clocks and quiet < QUIET_S and not sync:
        return {"action": "wait", "reason": f"pushed {hours(quiet)} ago, under {hours(QUIET_S)} of quiet; whoever pushed still owns it"}
    if pr.get("provenance") != ci_redrive().SAME_REPO:
        filed = (state.get("outside") or {}).get(key)
        if filed:
            # A CLOSED ALERT IS NO OWNER (ASK-7790). kipi-system #1090, a fork open
            # 11 days, read "outside-filed" every hour because its alert ASK-7019
            # was closed as Duplicate on 12-13 and nothing read the alert again.
            # A closed or missing alert raises the alert again through the sink,
            # which folds a repeat onto its fingerprint; Linear down keeps it as is.
            ident = filed.get("ticket") or ""
            gone = ""
            # Only a ticket can be closed. The sink may name its ledger instead (ASK-7789), and
            # asking Linear for that read "no longer exists", so the alert repeated every hour.
            if re.fullmatch(r"[A-Z][A-Z0-9]*-\d+", ident):
                try:
                    t = load_ticket(ident)
                except Exception:   # could not look is not "closed"
                    t = {"state_type": "unknown"}
                if t is None:
                    gone = f"its alert {ident} no longer exists"
                # Linear reports a Duplicate as its own state type, "duplicate",
                # not "canceled": ASK-7019 read back that way on 2026-12-21.
                elif t.get("state_type") in ("completed", "canceled", "duplicate"):
                    gone = f"its alert {ident} is {t.get('state_name') or t['state_type']}"
            if gone:
                return {"action": "outside",
                        "reason": f"{gone} and the PR is still open; the alert is raised again"}
            return {"action": "outside-filed",
                    "reason": f"outside the fleet; its alert {filed.get('ticket') or ''} was filed at {iso(filed['at'])}".replace("  ", " ")}
        return {"action": "outside",
                "reason": f"head provenance is {pr.get('provenance') or 'unstated'}: its branch and title are its author's, so it binds no ticket and pr-owner does not act on it"}
    if pr.get("ladder") and pr.get("ladder_waits") and not clocks:
        return capped(pr, state, load_ticket, now)
    if pr.get("ladder"):
        return {"action": "ladder", "reason": pr["ladder"] + "; cap-ladder.py takes it, pr-owner writes nothing"}
    rv, rv_desc = pr.get("reviewer", ("unreviewed", ""))
    # APPROVED AT ITS HEAD WAITS ON GITHUB (ASK-3866). The verdict record, not the status:
    # #1304 carried a delta APPROVE for its head while kipi/reviewer-approved still said
    # "cap", and a cap read as red is a close. `kept` takes the close exits away and does
    # not merge. Head moved, conflict or CI red is not kept, so those keep theirs.
    aw = approved_waits()
    rec = aw.record(worker_state_dir() / "pr-reviews", pr["slug"], pr["number"])
    ci_now = "green" if pr["ci"] == "green" or (pr["ci"] == "none" and pr.get("no_ci") is True) else pr["ci"]
    kept = aw.waits_on(rec, pr["head"], pr["mergeable"], ci_now, draft=pr["draft"])

    lv = pr.get("lessons")
    if lv and lv["batch"] and lv["on_base"] == lv["batch"] and not kept:
        return {"action": "close-superseded",
                "reason": f"every entry this batch adds to {LEDGER} is already on {pr['base']} ({lv['on_base']} of {lv['batch']})"}

    if pr["mergeable"] == "UNKNOWN":
        return {"action": "wait", "owner": "GitHub", "reason": "GitHub has not computed mergeability yet"}
    if pr["ci"] == "running":
        return {"action": "wait", "owner": "GitHub Actions", "reason": "checks still running: " + ", ".join(pr["ci_names"][:4])}
    # NO CHECK IS NOT GREEN (see ci_state). main() reads the base's workflow files
    # for a "none" PR; without that read there is nothing true to say about its CI.
    no_ci = pr.get("no_ci")
    if pr["ci"] == "none" and no_ci is None:
        return {"action": "hold",
                "reason": f"no CI check at this head, and pr-owner could not tell whether {pr['base']} has a workflow file"}
    # A HEAD PUSHED A MOMENT AGO HAS NO CHECK YET (PR #1535 round 7). With no clock in front of a
    # rework, one pushed seconds before the hourly run was sent back as red.
    if pr["ci"] == "none" and no_ci is False and now - (pr["pushed"] or pr["created"] or 0) < CHECKS_APPEAR_S:
        return {"action": "wait", "owner": "GitHub Actions",
                "reason": f"no check at this head yet, and it was pushed under {hours(CHECKS_APPEAR_S)} ago"}
    ci_ok = pr["ci"] == "green" or (pr["ci"] == "none" and no_ci is True)
    ci_said = ("CI green" if pr["ci"] == "green"
               else f"no CI check at this head and no workflow file on {pr['base']}, so the review is this repo's one check")
    if (rv == "approved" and ci_ok and pr["mergeable"] == "MERGEABLE"
            and pr["merge_state"] in MERGE_READY and not pr["draft"]):
        return {"action": "merge", "reason": f"approved ({rv_desc}), {ci_said}, mergeable, merge state {pr['merge_state']}"}
    if rv == "pending":
        said = f"reviewer status pending: {rv_desc}"
        if clocks:
            return {"action": "wait", "reason": said}
        # cap-ladder.py re-runs a held gate every 2h in the repos it sweeps; in any other, this
        # job runs the same --gate-only round. An ERROR is a file list that could not be read, so
        # it is asked again too: the one that never changed (a PR over 300 files) is fixed at its
        # source, review-risk-lib.sh _risk_paths().
        if not pr.get("risk_swept"):
            return {"action": "regate", "reason": f"{said}; cap-ladder.py does not sweep this repo"}
        return {"action": "wait", "owner": "cap-ladder.py (risk sweep)",
                "next": f"its next run, by {by_pt(now + CAP_LADDER_INTERVAL_S)}", "reason": said}

    red = []
    if pr["draft"]:
        red.append("draft")
    if pr["ci"] == "red":
        red.append("CI red: " + ", ".join(pr["ci_names"][:4]))
    if pr["ci"] == "none" and no_ci is False:
        red.append(f"no CI check reported at this head, though {pr['base']} has a workflow file")
    if pr["mergeable"] == "CONFLICTING" or pr["merge_state"] == "DIRTY":
        red.append("conflicts with " + pr["base"])
    if rv == "rejected":
        red.append(f"review: {rv_desc}")
    if rv == "cap" and not aw.approved_at(rec, pr["head"]):
        red.append(f"review cap: {rv_desc}")
    behind = False
    held = why_more = ""
    if not red and rv == "approved":
        gate = approved_gate(pr["merge_state"])
        if gate == 10:
            # GITHUB HOLDS THE MERGE, SO GITHUB GETS THE ORDER TO MAKE IT (2026-12-23). Unarmed,
            # nothing would merge it the moment the hold lifts. merge() arms auto-merge, which
            # GitHub still holds to every required check.
            why_held = (f"approved and {ci_said}, but GitHub says merge state {pr['merge_state']}; "
                        f"pr-verdict-lib.sh rework_gate calls that terminal, so it is never reworked or closed for it")
            if clocks or pr.get("armed"):
                return {"action": "wait", "owner": "GitHub auto-merge" if pr.get("armed") else None, "reason": why_held}
            return {"action": "merge", "reason": f"{why_held}; auto-merge is not armed"}
        if gate != 30:
            return {"action": "hold", "reason": f"pr-verdict-lib.sh rework_gate could not answer (rc {gate}) for merge state {pr['merge_state']}"}
        # BEHIND IS UPDATED, NOT CLOSED (PR #659 round 7, minor). rework_gate's 30
        # is a rebase round, and with no open ticket the red table closed an
        # approved, green, conflict-free PR whose one defect was its base moving,
        # with a close comment naming no rebase actor. GitHub can do that rebase
        # itself: `gh pr update-branch`, asked until GitHub moves the head.
        # Rounds 1 to 3 of PR #693 sent an update that did not take to the red
        # table: a close, then an hourly ask with no exit, then a close after 3
        # tries (the round-3 RCA). Each is a write of ours, so it is held instead:
        # a call that failed is asked again and act() says why; a call GitHub
        # accepted while the head stayed is held here, and asked again.
        if pr["merge_state"] != "BEHIND":
            red.append(f"approved, but GitHub says merge state {pr['merge_state']} (rework_gate: a rebase round)")
        else:
            behind = True
            tried = (state.get("updates") or {}).get(key) or {}
            if tried.get("head") == pr["head"] and tried.get("accepted"):
                held = (f"update-branch was asked at {iso(tried['accepted'])}, GitHub accepted it, "
                        f"and the head did not move")
            elif tried.get("head") == pr["head"] and tried.get("fails"):
                # Named here too, so a dry run says why the PR is still BEHIND.
                why_more = (f"update-branch failed {tried['fails']} time(s) at this head, last at "
                            f"{iso(tried['at'])}: {tried.get('err') or '?'}; asked again")
    if not red and rv == "unreviewed":
        past = (state.get("reviews") or {}).get(key) or {}
        if past.get("head") == pr["head"]:
            again = past.get("at", now) + (AGE_S if clocks else REVIEW_RETRY_S)
            if now < again:
                if clocks:
                    return {"action": "wait", "reason": f"a review was asked at this head at {iso(past['at'])}; waiting for its verdict"}
                # Nothing is live here, so that review is over. Not asked again at once: it
                # would take the run's one review from a PR nobody has read yet.
                return {"action": "wait", "next": f"pr-owner asks the review again from {by_pt(again)}",
                        "reason": f"a review was asked at this head at {iso(past['at'])}, none is running and no verdict landed"}
            # A review that crashed or did not land is a write of ours (HELD IS
            # NOT RED). It went to the red table, and a green PR closed 48h later.
            held = f"a review was asked at this head at {iso(past['at'])} and no verdict landed; asked again"
        if review_left <= 0:
            return {"action": "wait", "reason": (f"{held}, but " if held else "")
                    + f"{ci_said} and never reviewed; this run's one review is spent"}
        return {"action": "review", "held": held, "held_write": "review",
                "reason": held or f"{ci_said}, no reviewer verdict at this head"}
    if kept and not behind:
        # BEHIND still goes on to update-branch below: that is a move, not a close.
        why_kept = f"PR #{pr['number']} waits on GitHub: {kept}; pr-owner closes no PR that is approved at its head"
        if clocks or pr.get("armed"):
            return {"action": "wait", "owner": "GitHub auto-merge" if pr.get("armed") else None, "reason": why_kept}
        # The record approves this head. Where the status does not say so yet, the reviewer
        # posts it from the record (no model call); it is never merged past its own status.
        return {"action": "merge" if rv == "approved" else "regate", "reason": f"{why_kept}; auto-merge is not armed"}
    why = "; ".join(red) if red else f"approved, {ci_said}, conflict-free, BEHIND {pr['base']}"
    word = "behind" if behind else "red"
    if sync and red:  # red and `behind` cannot both hold: see where behind is set
        # Before the ticket table: it has no ticket, and "no ticket" there is a close.
        nxt = "the next kipi-update.sh run rebuilds the carry on current main"
        if red == ["conflicts with " + pr["base"]]:
            return {"action": "wait", "owner": "kipi-update.sh", "next": nxt, "reason": f"sync carry: {why}; {nxt}"}
        return {"action": "sync-red", "reason": f"sync carry: {why}; {nxt}, never closed here"}

    # A BEHIND PR READS ITS TICKET TOO (PR #693 round 1, minor, kept on purpose).
    # update-branch writes a commit onto the PR's branch, and a lane inside its
    # window may be working that branch, so the lane hold below applies to it.
    # With Linear down that hold cannot be asked, and could not look is not
    # "there is none", so the PR holds and the run exits 2, as every red PR does.
    ticket, err = resolve_ticket(pr, load_ticket)
    if err:
        return {"action": "hold", "reason": err}
    newer = opened_after_done(pr, ticket)
    open_ticket = newer or bool(ticket) and ticket["state_type"] not in ("completed", "canceled")
    if open_ticket and ticket["state_type"] == "started":
        if ticket.get("claim"):
            return {"action": "wait", "ticket": ticket, "reason": f"{word} ({why}), but {ticket['id']} has {ticket['claim']}"}
        held_by_hand = hand_started(ticket, f"{word} ({why})", now)
        if held_by_hand:
            return held_by_hand
        # Past this line the start was the fleet's or its lane ended. A close still waits the
        # whole window, as before: this one is age.
        if clocks and ticket.get("started") and now - ticket["started"] < ticket["lane_hours"] * 3600:
            return {"action": "wait", "ticket": ticket,
                    "reason": f"{word} ({why}), but {ticket['id']} started {hours(now - ticket['started'])} ago, inside the {ticket['lane_hours']}h window"}
    if behind:
        more = held or why_more
        return {"action": "update", "ticket": ticket, "held": held, "held_write": "update-branch",
                "reason": f"{why}; {more}" if more else why}
    if open_ticket:
        if worker_branch_issue(pr["branch"]) == ticket["id"] and not pr.get("no_worker"):
            # A REWORK IS PROMISED ONLY TO A TICKET THE WORKER PICKS (ASK-4099). The
            # rework comment says "so the worker reworks it", and for a Triage
            # ticket nothing did: linear-worker.sh ready() returns False for it, and
            # linear-sync.py requeue leaves every state but started alone. Waiting a rework
            # round there is 48 hours on nobody, so it closes now with the resume
            # note, the route a lane branch takes for the same reason.
            queue = worker_queue_states()
            if not queue:
                return {"action": "hold", "ticket": ticket,
                        "reason": f"{why}; no QUEUE_STATES in linear-worker.sh, so pr-owner cannot tell "
                                  f"whether the worker picks {ticket['id']}"}
            if ticket["state_type"] not in queue and not ((newer or ticket["state_type"] == "started") and "backlog" in queue):
                return {"action": "close-requeue", "ticket": ticket,
                        "reason": f"{why}; {ticket['id']} is {ticket['state_name'] or ticket['state_type']}, "
                                  f"which linear-worker.sh does not pick (it picks {', '.join(queue)}), "
                                  f"so no rework round is asked"}
            strike = (state.get("strikes") or {}).get(key) or {}
            if strike.get("head") == pr["head"]:
                if strike.get("noted") is False:
                    # THE 48 HOURS START WHEN THE NOTE LANDS (PR #693 round 4). The
                    # rework round is the worker's, and a note Linear did not take told no
                    # worker, so the 48h ran on nobody and ended in a close. The PR
                    # comment is up already; only the note is asked again.
                    return {"action": "rework", "ticket": ticket,
                            "reason": f"{why}; the rework comment went up at {iso(strike['at'])}, but "
                                      f"{ticket['id']}'s ticket note did not land, so the note is asked again"}
                # NO CLOSE COMES SOONER (2026-12-23). A rework used to be asked at 48h of age
                # and 12h of quiet at the earliest, so its close stood one age after that. A
                # rework asked in the first hour keeps that same close time.
                since = rework_since(pr, strike.get("at", now))
                if now - since < AGE_S:
                    # Started AFTER the ask: the worker took it and left no commit. Started
                    # before it: the requeue did not take, and its one alert is the exit.
                    if (not clocks and ticket["state_type"] == "started" and strike.get("asks", 1) < MAX_REQUEUES
                            and (ticket.get("started") or 0) > strike.get("at", now)):
                        return {"action": "rework", "ticket": ticket, "again": True,
                                "reason": f"{why}; {ticket['id']} was started again and nothing is live on it"}
                    return {"action": "wait", "ticket": ticket, "owner": "linear-worker.sh",
                            "next": f"its next pick of {ticket['id']}, first try by {by_pt(now + DISPATCH_INTERVAL_S)}; "
                                    f"no commit by {by_pt(since + AGE_S)} closes the PR, branch kept",
                            "reason": f"rework asked at {iso(strike['at'])}; waiting one age for a push"}
                return {"action": "close-requeue", "ticket": ticket,
                        "reason": f"{why}; rework asked at {iso(strike['at'])} and still red at the same head"}
            return {"action": "rework", "ticket": ticket, "reason": why}
        return {"action": "close-requeue", "ticket": ticket,
                "reason": f"{why}; {ticket['id']} is " + ("Done, and this PR was opened after that" if newer else "open, on another branch")}
    tail = f"{ticket['id']} is {ticket['state_name'] or ticket['state_type']}" if ticket else "no ticket named in the branch or title"
    return {"action": "close-comment", "ticket": ticket, "reason": f"{why}; {tail}"}


# ---------------------------------------------------------------- state

def load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        # An unreadable state file would forget every strike and rework a PR forever.
        raise SystemExit(f"REFUSED: state file {path} is unreadable ({exc}); not running on a blank memory")


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)


def prune_state(state: dict, listed: dict, now: int) -> int:
    """Drop per-PR records whose PR left its repo's open list 30 days ago. Returns how many.

    THE STATE FILE STAYS BOUNDED (ASK-4099). Every map here gained a key per PR;
    strikes lost theirs on a close and the rest kept theirs for good, so the file
    grew with every PR the fleet ever had. A record is dropped when its repo was listed in full this run,
    its PR is not in that list, and the record is KEEP_DAYS old. Open PRs are
    never pruned, so a reopened PR keeps its undo for as long as it stays open; a
    PR closed by pr-owner keeps it for 30 days, which is what its close comment
    says. A repo that was not read, or whose list reached LIST_LIMIT, is
    never pruned: absent from a list nobody read is not gone. A repo dropped from the
    fleet keeps its records, a bounded set, since nothing new is written for it.
    """
    dropped = 0
    for name in PER_PR_MAPS:
        entries = state.get(name)
        if not isinstance(entries, dict):
            continue
        for key in list(entries):
            slug = key.rpartition("#")[0]
            at = (entries[key] or {}).get("at") if isinstance(entries[key], dict) else None
            if slug in listed and key not in listed[slug] and now - int(at or 0) >= KEEP_S:
                del entries[key]
                dropped += 1
    return dropped


# ---------------------------------------------------------------- acting

def latest_findings(slug: str, number: int) -> str:
    # Read only. The worker's review record names: <owner>_<repo>__pr-<n>-<stamp>.md.
    d = worker_state_dir() / "pr-reviews"
    try:
        files = sorted(d.glob(f"{slug.replace('/', '_')}__pr-{number}-*.md"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return ""
    for f in files:
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        m = re.search(r"^FINDINGS:.*?^END FINDINGS", text, re.M | re.S)
        if m:
            return "\n".join(m.group(0).splitlines()[:40])
    return ""


def ticket_note(ticket: dict, line: str) -> tuple[bool | None, bool, str]:
    """(requeued, noted, what). Requeue a started ticket (linear-sync's one state writer), else a progress note.

    requeued is None when no requeue was asked (the ticket is not started). A
    requeue that moves the ticket posts the resume line as its own comment, so it
    is the note too.

    TWO WRITES, TWO RESULTS (PR #693 round 4, major). This returned one bool for
    both halves. Its one reader was the run's exit code, until round 4 also stored
    it as the strike's "noted": a requeue that failed while its note posted then
    read as "the note did not land", the note was posted again every hour, and the
    48h had no start, so the PR could not close. act() starts the 48h on noted and
    counts a failure on requeued.

    A FAILED REQUEUE IS NOT OK (PR #659 round 4, minor). It fell back to a
    progress note and act() still said "rework asked": the ticket stayed In
    Progress, so no worker picked it up, while the PR comment said it went back to
    Backlog, and 48h later the PR closed as "still red". The note is still posted
    so the resume line lands, and the run counts a failure and exits 2, which
    launchd-health-check.py reads.
    """
    sync = str(SCRIPTS / "linear-sync.py")
    requeued, lost = None, ""
    # A Done ticket reaches here only for a PR opened after it closed (opened_after_done()).
    done = ticket["state_type"] == "completed"
    if done or ticket["state_type"] == "started":
        rc, out, err = run([sys.executable, sync, "requeue", ticket["id"], "--exit", AGENT,
                            "--why", line, "--agent", AGENT] + (["--from-done"] if done else []))
        if rc == 0:
            return True, True, out.strip() or "requeued"
        requeued = False
        lost = f"WARN requeue failed, {ticket['id']} is still {ticket['state_name'] or 'started'} ({' '.join((err or out).split())[-120:]}); "
    rc, out, err = run([sys.executable, sync, "progress", ticket["id"], line, "--agent", AGENT])
    if rc != 0:
        return requeued, False, lost + f"WARN note did not post: {' '.join((err or out).split())[-160:]}"
    return requeued, True, lost + "note posted"


def note_write(requeued, noted) -> str:
    """The Linear write that did not take, as its held alert names it, or "" when both did."""
    if requeued is False:
        return "requeue" if noted else "requeue and note"
    return "" if noted else "note"


PV_LIB = SCRIPTS / "pr-verdict-lib.sh"


def merge_method(n: str, cwd, env) -> str:
    """"--merge" when the PR carries a merge parent outside its base, else "--squash".

    ASK-1846 (PR #1123 round 1, major): automerge_arm learned this and pr-owner's own
    merge did not, so a PR like #372 was still squashed here and lost its second parent.
    Asked of the lib's _pv_outside_merge_parent, not re-derived, so the two callers
    cannot disagree. Could not tell is "--squash", the lib's own rule."""
    rc, out, _ = run(["bash", "-c", '. "$1" && _pv_outside_merge_parent "$2" "$3"', "_",
                      str(PV_LIB), str(n), str(cwd)], env=env, cwd=cwd)
    return "--merge" if rc == 0 and out.strip() else "--squash"


def merge(pr: dict) -> tuple[bool, str]:
    """`gh pr merge --auto --squash <n>` from the repo's checkout. (ok, what happened).

    The gate's shape has no -R, so the checkout names the repo, as it does for
    automerge_arm. Before the merge, the PR is read from that same checkout: the
    same URL proves gh resolves this repo there, and the same head stands in for
    the --match-head-commit pin the gate does not allow. That pin was atomic and
    this read is about a second early; on a protected repo a head pushed in that
    second is held by GitHub, whose kipi/reviewer-approved is per head. After the
    merge, the PR is read back: --auto arms auto-merge on any state gh does not
    call mergeable now, and gh prints nothing either way when no terminal is
    attached, so the log says merged, armed, or neither merged nor armed (a failure).
    """
    n, cwd, env = str(pr["number"]), pr["path"], gh_env()

    def view(fields):
        rc, out, err = run(["gh", "pr", "view", n, "--json", fields], env=env, cwd=cwd)
        if rc != 0:
            raise RuntimeError(" ".join((err or out).split())[:160] or f"gh exited {rc}")
        got = json.loads(out or "{}")
        return got if isinstance(got, dict) else {}

    try:
        seen = view("url,headRefOid")
    except (RuntimeError, ValueError) as exc:
        return False, f"the pre-merge read from {cwd} failed ({exc}); not merged"
    if seen.get("url") != pr["url"]:
        return False, f"gh in {cwd} reads PR #{n} as {seen.get('url') or '?'}, not {pr['url']}; not merged"
    if seen.get("headRefOid") != pr["head"]:
        return False, (f"the head moved from {pr['head'][:8]} to {(seen.get('headRefOid') or '?')[:8]} since the read; "
                       f"not merged, and the new head is decided on its own")
    rc, out, err = gh_write(["pr", "merge", "--auto", merge_method(n, cwd, env), n], cwd=cwd, env=env)
    if rc != 0:
        return False, f"merge failed: {' '.join((err or out).split())[:200]}"
    try:
        after = view("state,autoMergeRequest")
    except (RuntimeError, ValueError) as exc:
        return False, f"the merge exited 0 but its read-back failed ({exc})"
    if after.get("state") == "MERGED":
        return True, "merged"
    if after.get("autoMergeRequest"):
        return True, "auto-merge armed; GitHub merges it when its required checks pass"
    return False, f"gh exited 0, but the PR is neither merged nor armed (state {after.get('state') or '?'})"


def act(pr: dict, d: dict, state: dict, now: int) -> tuple[bool, str, str]:
    """Apply one decision. (ok, what happened, the write that did not take or "")."""
    slug, n, head, branch = pr["slug"], str(pr["number"]), pr["head"], pr["branch"]
    key = f"{slug}#{n}"
    short = head[:8]
    if d["action"] == "outside":
        notify = os.environ.get("KIPI_NOTIFY") or str(SCRIPTS / "slack-notify.sh")
        rc, out, err = run(["bash", notify, outside_alert(pr, d["reason"])])
        if rc != 0:
            return False, f"alert did not file: {' '.join((err or out).split())[-160:]}", "alert"
        ident = filed_ticket(out)
        if not ident:
            return False, (f"the alert sink exited 0 but named no ticket "
                           f"({' '.join((out or err).split())[-160:]}); not recorded, the next hourly run asks again"), "alert"
        state.setdefault("outside", {})[key] = {"head": head, "at": now, "ticket": ident}
        save_state(state_path(), state)
        return True, f"alert filed on {ident} (once per PR)", ""
    if d["action"] == "sync-red":
        what = held_alert(pr, d, d["reason"], "sync-red", state, now)
        ok = bool(alert_filed(pr, state, "sync-red/sync-red"))
        return ok, what, "" if ok else "alert"
    if d["action"] == "restack":
        # Recorded BEFORE the run, as a review is: a restack that crashes is not asked
        # again every hour. pr-restack.py works in a throwaway worktree of the PR's own
        # repo and pushes only a clean merge; a conflict leaves the branch untouched.
        # A CONFLICT IS NOT DONE, AND THE SAME PAIR OF HEADS IS NOT ASKED TWICE (ASK-7759
        # wave 3). The first 4 live restacks all printed "restacked 0, conflicted 1" and
        # were counted as success ("0 failed"), and each would rerun a day later against
        # the same PR head and the same main for the same conflict. Now a conflict is
        # recorded with both heads, counted apart ("restack-conflicted"), and its line
        # names who takes the PR next. Not an alert: a consumer exists.
        # NEVER TWICE ON THE SAME PAIR OF HEADS, WHATEVER THE OUTCOME (wave 4). With the
        # day rule gone, the heads are the one bound: a restack that ran ("current",
        # nothing to push), conflicted or was rejected gives the same answer again until
        # the PR head or main moves. A record from before outcomes were kept has none,
        # and runs: #1048, #1051 and #1060 were stamped by the code that had no resolver.
        prior = (state.get("restacks") or {}).get(key) or {}
        base = pr["base"] or "main"
        tip = remote_tip(pr["path"], base)
        nxt = restack_next(now, pr)
        outcome = prior.get("outcome") or ""
        if (outcome in ("ran", "conflicted", "refused") and prior.get("head") == head
                and tip and prior.get("main") == tip):
            state.setdefault("restacks", {})[key] = {**prior, "at": now}
            save_state(state_path(), state)
            said = {"conflicted": "conflicted", "refused": f"was refused ({prior.get('why') or 'no reason printed'})",
                    "ran": "ran and left it CONFLICTING"}.get(outcome, outcome)
            return True, (f"NOT DONE, not run again: the restack at {iso(prior.get('at') or now)} {said} and "
                          f"neither head moved (PR {short}, {base} {tip[:8]}); {nxt}"), \
                "conflicted" if outcome == "conflicted" else "refused" if outcome == "refused" else "skipped"
        # A REFUSED PUSH IS ABOUT THE BRANCH (finding a). Tried again when a head moves,
        # up to RESTACK_MAX_REFUSED refusals; then the worker's round and the ladder own it.
        if outcome == "refused" and int(prior.get("refusals") or 0) >= RESTACK_MAX_REFUSED:
            return True, (f"NOT DONE, not run again: the push was refused {prior.get('refusals')} times, last "
                          f"at {iso(prior.get('at') or now)} ({prior.get('why') or 'no reason printed'}); {nxt}"), "refused"
        # Where the day rule is left, the part of #1373's reason the heads cannot answer:
        # main's tip could not be read (a moved head cannot be proved), or pr-restack.py
        # crashed ("a restack that crashes is not asked again every hour"). Same PR head
        # inside RESTACK_EVERY_S is not rerun, and the line says which of the two held it.
        if ((not tip or outcome == "crashed") and prior.get("head") == head
                and now - int(prior.get("at") or 0) < RESTACK_EVERY_S):
            why = "pr-restack.py crashed on this head" if outcome == "crashed" else \
                f"origin's {base} tip could not be read, so a moved head cannot be proved"
            return True, (f"not run: {why}; then a PR head is restacked once per {hours(RESTACK_EVERY_S)}, "
                          f"next from {iso(int(prior.get('at') or 0) + RESTACK_EVERY_S)}"), "skipped"
        refusals = int(prior.get("refusals") or 0) if outcome == "refused" else 0
        state.setdefault("restacks", {})[key] = {"head": head, "at": now, "main": tip, "refusals": refusals}
        save_state(state_path(), state)
        log = state_path().parent / "restacks" / f"{slug.replace('/', '_')}-pr-{n}.log"
        rc, tail = run_logged([sys.executable, str(SCRIPTS / "pr-restack.py"), "--only", n], log,
                              timeout=900, cwd=pr["path"])
        summary = tail[tail.find("examined"):] if "examined" in tail else tail
        if rc != 0:
            state["restacks"][key]["outcome"] = "crashed"
            save_state(state_path(), state)
            return False, f"pr-restack.py exited {rc} (log {log}): {summary}", "restack"
        got = {k: int(m.group(1)) for k in ("restacked", "conflicted", "failed")
               for m in [re.search(rf"{k} (\d+)", summary)] if m}
        if got.get("restacked", 0) == 0 and got.get("failed", 0) > 0:
            # pr-restack.py returns 0 with "failed 1" when the remote rejects the push; that
            # was recorded "ran" and repeated a day later (wave 3 verifier, finding a).
            why = restack_refusal(log, n) or "pr-restack.py printed no reason"
            state["restacks"][key].update(outcome="refused", why=why, refusals=refusals + 1)
            save_state(state_path(), state)
            return True, (f"NOT DONE, recorded as failed: the push was refused ({why}; log {log}), refusal "
                          f"{refusals + 1} of {RESTACK_MAX_REFUSED}; {nxt}"), "refused"
        if got.get("conflicted", 0) > 0 and got.get("restacked", 0) == 0:
            state["restacks"][key]["outcome"] = "conflicted"
            save_state(state_path(), state)
            return True, f"NOT DONE, conflicted (log {log}): {summary}; {nxt}", "conflicted"
        state["restacks"][key]["outcome"] = "ran"
        save_state(state_path(), state)
        return True, f"pr-restack.py ran: {summary}", ""
    if d["action"] == "merge":
        ok, what = merge(pr)
        return ok, what, "" if ok else "merge"
    if d["action"] == "update":
        # A FAILED CALL IS NOT A FAILED REBASE (PR #693 round 1, major). The record
        # was written before the call, as a review's is, so a 502 read next hour as
        # "the head did not move" and sent an approved, green PR down the rework
        # ladder to a close. Now the call's outcome is recorded after the call: a
        # failure as a count, an accepted call as "accepted".
        # A FAILURE IS HELD, NOT COUNTED TO A CLOSE (PR #693 rounds 2 to 4). Round 2
        # left a failure unrecorded, round 3 counted 3 and closed. A failure is a
        # write of ours (HELD IS NOT RED): it is recorded with its count and error,
        # the run exits 2, and main() files the PR's one alert. "accepted" is when
        # GitHub last took the call, which decide() reads to tell a call that did
        # not take from one that is still to land.
        prev = (state.get("updates") or {}).get(key) or {}
        prev = prev if prev.get("head") == head else {}
        rc, out, err = gh_write(["pr", "update-branch", n, "-R", slug])
        fails, msg, accepted = prev.get("fails") or 0, prev.get("err") or "", prev.get("accepted")
        if rc != 0:
            fails, msg = fails + 1, " ".join((err or out).split())[:160]
        else:
            accepted = now
        state.setdefault("updates", {})[key] = {"head": head, "at": now, "fails": fails, "err": msg, "accepted": accepted}
        save_state(state_path(), state)
        if rc != 0:
            return False, (f"update-branch failed {fails} time(s) at this head: {msg}; held, not closed: "
                           f"the next run asks again until GitHub moves the head"), "update-branch"
        return True, (f"update-branch asked; GitHub writes a new head, and pr-owner decides it again after "
                      f"{hours(QUIET_S)} of quiet (a new head needs its own review)"), ""
    if d["action"] == "review":
        argv = ["bash", str(ROOT / "kipi"), "review", n, "--repo", pr["path"], "--post"]
        ticket, _ = resolve_ticket(pr, read_ticket)
        if ticket:
            argv += ["--issue", ticket["id"]]
        # The attempt is recorded BEFORE the run: a review that crashes must not be
        # asked again every hour on the same head (one review per head, then red).
        state.setdefault("reviews", {})[key] = {"head": head, "at": now}
        save_state(state_path(), state)
        log = state_path().parent / "reviews" / f"{slug.replace('/', '_')}-pr-{n}.log"
        rc, tail = run_logged(argv, log, timeout=2700)
        if rc == REVIEW_ENV_RC:
            state["reviews"].pop(key, None)
            save_state(state_path(), state)
            detail = f": {tail}" if tail else ""
            return False, (f"the reviewer exited {rc}, its code for a machine condition (no review ran, no status "
                           f"posted); not recorded as asked, so the next run asks again (log {log}){detail}"), "review"
        if rc == 0:
            return True, "review posted", ""
        if rc >= 128 or rc < 0:
            sig = rc - 128 if rc >= 128 else -rc
            try:
                name = f" ({signal.Signals(sig).name})"
            except ValueError:
                name = ""
            detail = f": {tail}" if tail else ""
            return False, f"review process terminated by signal {sig}{name} (log {log}){detail}", "review-signal"
        detail = f": {tail}" if tail else ""
        return False, f"review exited {rc} (log {log}){detail}", "review"
    if d["action"] == "regate":
        # No model call and no round: the reviewer posts this head's recorded approval through
        # its one status writer and asks the risk gate again, as cap-ladder.py's sweep does.
        argv = ["bash", str(ROOT / "kipi"), "review", n, "--repo", pr["path"], "--post", "--gate-only"]
        ticket, _ = resolve_ticket(pr, read_ticket)
        if ticket:
            argv += ["--issue", ticket["id"]]
        log = state_path().parent / "reviews" / f"{slug.replace('/', '_')}-pr-{n}-gate-only.log"
        rc, tail = run_logged(argv, log, timeout=600)
        if rc == 0:
            return True, "the reviewer posted the recorded verdict again", ""
        return False, f"the gate-only round exited {rc} (log {log})" + (f": {tail}" if tail else ""), "regate"
    if d["action"] == "rework" and (d.get("capped") or d.get("again")):
        # Back to the queue, no PR comment and no close clock: a capped PR is never closed
        # here, and a second ask at one head keeps the first one's close time.
        ticket, which = d["ticket"], "capped" if d.get("capped") else "strikes"
        requeued, noted, what = ticket_note(ticket, f"Resume from branch {branch} at {short}. pr-owner (ASK-3962): "
                                                    f"nothing is live on PR #{n} and it needs a commit ({d['reason']}).")
        # Counted whether or not it took, so a Linear outage posts at most MAX_REQUEUES notes.
        rec = (state.get(which) or {}).get(key) or {}
        rec = rec if rec.get("head") == head else {"head": head, "at": now}
        rec["asks"] = rec.get("asks", 0 if d.get("capped") else 1) + 1
        state.setdefault(which, {})[key] = rec
        save_state(state_path(), state)
        write = note_write(requeued, noted)
        return not write, f"{ticket['id']} back in the worker's queue; {what}", write
    if d["action"] == "rework":
        ticket = d["ticket"]
        left = hours(rework_since(pr, now) + AGE_S - now)
        line = (f"Resume from branch {branch} at {short}. pr-owner (ASK-3962): PR #{n} is red ({d['reason']}). "
                f"It stays open once; still red at {short} after {left}, it closes with the branch kept.")
        # THE COMMENT SAYS WHAT ticket_note() DOES (PR #659 contract test). Only a
        # started ticket is requeued. A Backlog or Todo one is already in the
        # worker's queue and gets the resume note; "goes back to Backlog" on a Todo
        # ticket was a sentence nothing made true.
        strike = (state.get("strikes") or {}).get(key) or {}
        if not (strike.get("head") == head and strike.get("noted") is False):
            where = (f"{ticket['id']} goes back to Backlog" if ticket["state_type"] in ("started", "completed")
                     else f"{ticket['id']} stays {ticket['state_name'] or ticket['state_type']} and gets a resume note")
            body = (f"pr-owner (ASK-3962): this PR is red and nothing has pushed for {hours(now - (pr['pushed'] or now))}.\n\n"
                    f"Why: {d['reason']}\n\n{where} so the worker reworks it on {branch}. "
                    f"If the head is still {short} after {left}, this PR closes with the branch kept.")
            rc, out, err = gh_write(["pr", "comment", n, "-R", slug, "--body", body])
            if rc != 0:
                return False, f"comment failed: {' '.join(err.split())[:160]}; no strike, the next run asks again", "comment"
            # Saved before the note, so a run that dies here asks the note, not a second comment.
            strike = {"head": head, "at": now, "why": d["reason"][:200], "noted": False}
            state.setdefault("strikes", {})[key] = strike
            save_state(state_path(), state)
        requeued, noted, what = ticket_note(ticket, line)
        write = note_write(requeued, noted)
        if noted:
            strike.update({"at": now, "noted": True})
            save_state(state_path(), state)
        if not write:
            return True, f"rework asked; {what}", ""
        if noted:
            # The note landed, so the 48h start here. A requeue asked again would post
            # the note again each hour (round 4, major), so its one alert is the exit:
            # it names the ticket that is still started. A sink that cannot file it
            # queues it, and alert-to-linear.py's next filing retries it (_queue_for_retry).
            return False, (f"rework asked; {what}; the note landed, so the 48h start now. The requeue is not "
                           f"asked again, since each ask would post the note again"), write
        return False, (f"rework asked; {what}; the 48h start when the note lands, "
                       f"so the next run asks the note again"), write
    if d["action"] in ("close-superseded", "close-requeue", "close-comment"):
        ticket = d.get("ticket")
        findings = latest_findings(slug, pr["number"])
        body = (f"Closed by pr-owner (ASK-3962), the hourly owner of every open fleet PR.\n\n"
                f"Why: {d['reason']}.\n\n"
                f"Branch {branch} is kept at {short}. Nothing was deleted. Reopen this PR within {KEEP_DAYS} days to undo.")
        if d["action"] == "close-requeue":
            body += f"\n\n{ticket['id']} gets a resume note: resume from branch {branch} at {short}."
        if findings:
            body += "\n\nLast review findings:\n```\n" + findings + "\n```"
        rc, out, err = gh_write(["pr", "close", n, "-R", slug, "--comment", body])
        if rc != 0:
            return False, f"close failed: {' '.join(err.split())[:160]}", "close"
        (state.setdefault("strikes", {})).pop(key, None)
        (state.setdefault("reopened", {})).pop(key, None)   # a second reopen is a new 48h
        state.setdefault("closed", {})[key] = {"head": head, "at": now, "action": d["action"]}
        save_state(state_path(), state)
        what, write = "closed, branch kept", ""
        if ticket and d["action"] == "close-requeue":
            line = (f"Resume from branch {branch} at {short}. pr-owner (ASK-3962) closed PR #{n} ({d['reason']}). "
                    f"Branch kept; reopen the PR within {KEEP_DAYS} days to undo.")
            requeued, noted, note = ticket_note(ticket, line)
            write = note_write(requeued, noted)
            what += "; " + note
            if write:
                # A closed PR leaves the open list, so no later run decides it and this is
                # not asked again (round 4, minor: the docstring said it was). Its alert
                # is the record: held_text() names the ticket and the resume line, and a
                # sink that cannot file it queues it for alert-to-linear.py's next filing.
                what += "; not asked again, the PR is closed: its alert carries the resume line"
        return not write, what, write
    return True, "nothing to do", ""


# ---------------------------------------------------------------- main

WRITES = ("outside", "sync-red", "restack", "merge", "update", "review", "regate", "rework", "close-superseded", "close-requeue", "close-comment")


def key_unasked(state: dict, pr: dict) -> bool:
    """True when act() took its review record back: the reviewer exited 9, no review ran."""
    return f"{pr['slug']}#{pr['number']}" not in (state.get("reviews") or {})


def main(argv=None) -> int:
    """EXIT 3 FOR EVERY REFUSAL (PR #659 round 4, minor). fleet_repos, load_state
    and gh_write refuse with SystemExit("REFUSED: ..."), which Python exits as 1,
    the same code as a crash, while the docstring and main()'s own refusals say 3.
    launchd-health-check.py reads the code, so the two must not look alike."""
    try:
        return _run(argv)
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
            return 3
        raise


def _run(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Give every open fleet PR an owner (ASK-3962).")
    ap.add_argument("--apply", action="store_true", help="act; without it, print and write nothing")
    ap.add_argument("--skip", action="append", default=[], metavar="REPO#N",
                    help="leave one PR alone this run (owner/repo#n or repo#n); repeatable")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 64  # -h printed its help and is done (PR #659 round 5, nit)

    floor = floor_desc()
    if not floor:
        print("REFUSED: no FLOOR_DESC in reviewer-floor.sh, so a never-reviewed PR cannot be told "
              "from a rejected one", file=sys.stderr)
        return 3
    if not archive_guard().is_file():
        print(f"REFUSED: the archive guard {archive_guard()} is missing, so the archived engagement "
              "(RULE-2026-10-23-B) cannot be told apart. Not sweeping.", file=sys.stderr)
        return 3

    mode = "apply" if args.apply else "dry"
    spath = state_path()
    lock = None
    if args.apply:
        spath.parent.mkdir(parents=True, exist_ok=True)
        lock = open(spath.with_name("lock"), "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("another pr-owner run holds the lock; this run does nothing")
            return 0
    state = load_state(spath)
    now = now_s()

    rows, targets = fleet_repos(ROOT)
    if not rows:
        print("REFUSED: fleet_candidates returned no repo at all, not even home", file=sys.stderr)
        return 3
    counts = {k: 0 for k in ("skip", "reopened", "outside-filed", "ladder", "lane", "queued", "young", "wait", "hold") + WRITES
              + tuple(f"restack-{w}" for w in RESTACK_APART)}
    n_repos = n_excluded = n_unreadable = n_prs = n_failed = n_unowned = 0
    review_left = 1
    gave_back = False   # a review the machine refused gives its place back once per run
    listed: dict = {}   # slug -> every open PR key, for repos listed in full (prune_state)
    no_ci_at: dict = {}  # (slug, base) -> no_workflows(), one read per base per run
    sync_only = sync_repos(ROOT, rows, targets)
    for name, path, _remote in rows + sync_only:
        n_repos += 1
        only_sync = (name, path, _remote) in sync_only
        if only_sync and not os.path.isdir(path):
            n_excluded += 1
            print(f"EXCLUDED {name}: the registry path {path} does not exist on this machine; not read")
            continue
        try:
            denied = archived(path, name)
        except RuntimeError as exc:
            n_unreadable += 1
            print(f"UNREADABLE {name}: {exc}; not read")
            continue
        if denied:
            n_excluded += 1
            print(f"EXCLUDED {name}: the archive guard refuses it (RULE-2026-10-23-B); not read")
            continue
        if Path(path, ".kipi-no-dispatch").exists():
            n_excluded += 1
            print(f"EXCLUDED {name}: {path}/.kipi-no-dispatch is present (kill switch)")
            continue
        slug = slug_for(ROOT, path, targets)
        if not slug:
            n_unreadable += 1
            print(f"UNREADABLE {name}: no GitHub slug for {path}")
            continue
        try:
            denied = archived(path, slug)
        except RuntimeError as exc:
            n_unreadable += 1
            print(f"UNREADABLE {name} ({slug}): {exc}; not read")
            continue
        if denied:
            n_excluded += 1
            print(f"EXCLUDED {name} ({slug}): the archive guard refuses it; not read")
            continue
        try:
            raw = gh_json(["pr", "list", "-R", slug, "--state", "open", "--limit", str(LIST_LIMIT), "--json", PR_FIELDS])
        except (RuntimeError, ValueError) as exc:
            n_unreadable += 1
            print(f"UNREADABLE {name} ({slug}): gh pr list failed: {exc}")
            continue
        if len(raw or []) < LIST_LIMIT:
            listed[slug] = {f"{slug}#{int(r['number'])}" for r in raw or []}
        for item in sorted(raw or [], key=lambda r: int(r["number"])):
            n_prs += 1
            pr = normalize(slug, name, path, item)
            tag = f"{slug}#{pr['number']} ({pr['branch']})"
            # Every PR is read in full, at any age: a decision on a list row alone is what
            # "young" was.
            try:
                if pr["provenance"] == ci_redrive().SAME_REPO:
                    detail = gh_json(["pr", "view", str(pr["number"]), "-R", slug, "--json", DETAIL_FIELDS])
                    pr = normalize(slug, name, path, {**item, **(detail or {})})
                    pr["no_worker"] = only_sync   # linear-worker.sh does not run in this repo
                    evidence(pr, floor, no_ci_at)
                else:
                    # A fork's commits and nothing else: the 12h quiet gate needs
                    # its last push (round 3, minor). No status, no Linear.
                    detail = gh_json(["pr", "view", str(pr["number"]), "-R", slug, "--json", "commits"])
                    pr = normalize(slug, name, path, {**item, **(detail or {})})
                    pr["lane"] = ""   # its names are its author's, so no lane of ours is read from them
            except (RuntimeError, ValueError) as exc:
                counts["hold"] += 1
                n_unreadable += 1
                print(f"hold {tag}: {owner_line(pr, {'action': 'hold'}, now)}; why: could not read it ({exc})")
                continue
            # BASE TIP IS READ LIVE, LIKE act() RECORDS IT (PR #1531 round 3, major). gh's
            # baseRefOid is a snapshot on the PR record, not the base branch's live
            # tip, so comparing it with state["restacks"][key]["main"] (written by
            # act() from remote_tip) made the lessons terminal check False on every
            # run. A recorded conflict is the one case that reaches that check, at a cost
            # of one ls-remote per conflicted lessons PR per run.
            if (pr.get("branch") or "").startswith(LESSONS_PREFIX):
                prior = (state.get("restacks") or {}).get(f"{slug}#{pr['number']}") or {}
                if prior.get("outcome") == "conflicted" and prior.get("head") == pr.get("head"):
                    pr["base_now"] = remote_tip(pr["path"], pr["base"] or "main")
            d = decide(pr, now, state, read_ticket, review_left, set(args.skip))
            owner = owner_line(pr, d, now)
            n_unowned += owner.startswith("owner: NOBODY")
            said = f"{owner}; why: {d['reason']}"
            counts[d["action"]] += 1
            if d["action"] == "reopened" and args.apply:
                key = f"{slug}#{pr['number']}"
                if ((state.get("reopened") or {}).get(key) or {}).get("head") != pr["head"]:
                    state.setdefault("reopened", {})[key] = {"head": pr["head"], "at": now}
                    save_state(spath, state)
            if d["action"] == "hold":
                # A HOLD IS AN UNREAD PR (PR #659 round 5, minor). With Linear down
                # every red PR holds, and exit 0 told launchd-health-check.py the
                # run owned them. Same exit 2 as a GitHub read that failed.
                n_unreadable += 1
            if d["action"] == "review":
                review_left -= 1
            if d["action"] not in WRITES:
                print(f"{d['action']} {tag}: {said}")
                continue
            if mode == "dry":
                print(f"[dry] would {d['action']} {tag}: {said}")
                continue
            ok, what, write = act(pr, d, state, now)
            if d["action"] == "review" and not ok and key_unasked(state, pr) and not gave_back:
                # One sync PR exited 9 every hour, and two PRs behind it in the list read
                # "this run's one review is spent" every hour (2026-12-23).
                gave_back, review_left = True, review_left + 1
            if d.get("held"):
                # decide() saw a write of ours that did not take; asking again can land, but this run did not prove it.
                ok, what, write = False, f"held, not closed (the reason says why); {what}", write or d.get("held_write") or "held"
            recount(counts, d["action"], ok, write)
            if not ok:
                n_failed += 1
                if d["action"] not in ("outside", "sync-red"):  # an alert failing is its own retry, at act()
                    what += "; " + held_alert(pr, d, what, write, state, now)
            print(f"{d['action'].upper()} {tag}: {said} -> {what}")

    # A dry run prunes a copy, so it can say what --apply would drop and still write nothing.
    pruned = prune_state(state if args.apply else json.loads(json.dumps(state)), listed, now)
    if pruned:
        print(f"{'pruned' if args.apply else 'would prune'} {pruned} state entr{'y' if pruned == 1 else 'ies'}: "
              f"their PRs left a fully listed repo's open list at least {KEEP_DAYS} days ago")
    if args.apply:
        state["last_run"] = {"at": iso(now), "repos": n_repos, "prs": n_prs, "failed": n_failed,
                             "counts": {k: v for k, v in counts.items() if v}}
        save_state(spath, state)
    summary = ", ".join(f"{k} {v}" for k, v in counts.items() if v) or "nothing"
    print(f"-- {mode}: {n_repos} repo(s), {n_excluded} excluded, {n_unreadable} unreadable; "
          f"{n_prs} open PR(s): {summary}; {n_failed} failed; {n_unowned} with NOBODY")
    # NO OWNER IS AN ANSWER, NOT A CRASH (PR #1535 round 2, major 1). It can stand for days,
    # and as exit 2 it kept the job red in launchd-health-check.py, where a crash has to show.
    # launchd-verdict-exits.json declares 4 (3 is taken: refused). An alert that did not file is 2.
    if n_unreadable or n_failed:
        return 2
    return 4 if n_unowned else 0


if __name__ == "__main__":
    sys.exit(main())
