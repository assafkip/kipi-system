#!/usr/bin/env python3
"""pr-owner.py -- every open PR in a fleet repo gets an owner, whatever its branch (ASK-3962).

Usage:
  python3 q-system/.q-system/scripts/pr-owner.py [--apply] [--skip <owner/repo#n | repo#n>]...

Dry by default: it prints what it would do and writes nothing, not even its state
file. --apply acts. Hourly as com.kipi.pr-owner, from its own pinned checkout
(job-checkouts.json, kipi-job-pinned.sh). Each apply run asks the break-glass hatch
to close-overdue.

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
Then, per repo: a `.kipi-no-dispatch` in its path or its dispatch copy (repo-preflight.sh's kill switch)
leaves one "ready" line per open PR and no write on GitHub or Linear (the weekly cloud run's `upkeep/` PR
alone is finished, pause or not: founder, 2027-01-01, "Finish it by itself"), and the archived engagement (RULE-2026-10-23-B) is asked of the founder's
hook ps-archive-deny.sh before anything reads the repo. A missing hook refuses the
run. Client repos are in (RULE-2026-10-30-A).

WHAT IT DOES TO ONE PR, decide() below. The 48h age and 12h quiet windows only defer
pr-owner's writes; neither supplies an owner. A live lane marker, worker claim,
running review, or cap ladder supplies it instead; otherwise the line says NOBODY.
The design on ASK-3962 put the 12 hours in front of closes only; the second live
dry run (2026-11-08 20:4xZ) would then have run a review on acme #8 minutes after
an agent pushed it and held its review on purpose. So it gates every write. Then:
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
    whose only non-green status was the advisory kipi/codex-approved to the red
    close table. The CI read is the guard; GitHub's merge state is not.
  * approved, CI green and conflict-free, but BEHIND its base: `gh pr
    update-branch`, asked again each run until GitHub moves the head (BEHIND IS
    UPDATED, NOT CLOSED, in decide()).
  * no PRD OS order in a road repo: open and verify one from the diff, push it, then review (ASK-3829 step C3).
  * an approved PR with an open order: seal and push it, then review; an unanswered verify asks road.yml again (ASK-3829).
    A file that no order of the PR allows is refused before the close. Where the road judge still says no after the
    close, the PR is told once, in the judge's words, and closes 48 hours later (ASK-8339).
  * CI green and never reviewed: `kipi review <n> --repo <path> --post`, at most one
    per run, at most one per head per 48 hours.
  * red (CI failure, conflict, REQUEST CHANGES or BLOCK or no verdict, review cap,
    draft, approved but not mergeable, no check at a head whose base has workflows):
      - open ticket whose worker branch sana/<id> this is: ask linear-worker.sh
        --next-actor. A named mover means wait; no answer holds. A held ticket
        waits 96 quiet hours, then closes with its branch kept and a resume note.
      - open ticket on any other branch: close, then the same resume note.
      - no ticket, or a closed one: close with a comment.
  * checks still running, or GitHub has not computed mergeability: wait.
  * a kipi-sync/ carry PR in the same repo: no 48h age and no 12h quiet.
    Red files one alert per head. It closes, branch kept, when it is open for 48h and
    its head did not move for 48h, once per head (is_sync_pr()).
THE RED TABLE READS THE PR, NEVER OUR OWN WRITES (PR #693, its round-3 RCA). It
reads what GitHub says about the PR, never pr-owner's record of its own writes. A
write of pr-owner's own that fails or does not take (a gh call that errors, an
update-branch GitHub accepts while the head stays, a review whose verdict does not
land, a requeue or note Linear does not take) is environmental,
.claude/rules/self-healing-retry.md rule 5: it says nothing about the PR. So the
run exits 2, one alert per PR, head and failed write goes to slack-notify.sh
(HELD IS NOT RED, at held_alert()), and pr-owner never closes a PR because its own write failed.
Asked again on a later run: a gh write, an update-branch, or a review (after 48h).
Not asked again, so its alert is the record: a requeue that failed while its note
landed, and the note after a close, since a closed PR leaves the open list; that
alert names the ticket and carries the resume line.
A close never deletes the branch. Reopening the PR undoes it: a PR open at the
head pr-owner closed it at is left alone until a new push (state["closed"]).
The close comment says "Reopen this PR within 30 days to undo", and the ticket
note says "reopen the PR within 30 days to undo": after that the record is pruned
(THE STATE FILE STAYS BOUNDED, at prune_state()).

A FORK IS NEVER ACTED ON (PR #659 round 1, major). On a public repo the branch
name and the title are strings the PR's author chose, and both bind a PR to a
ticket here. A stranger's PR on `sana/ask-2540` would otherwise drive a live
lane's ticket. So provenance is read before any ticket is,
through ci-redrive.py's head_provenance (the rule review-redrive.py imports too),
and a fork or an unstated head gets `outside`: no read of Linear, no comment, no
close. It waits behind the same 48h age and 12h quiet as every PR (round 3,
minor: a drive-by PR reached Sana's queue within the hour). Its next actor is the
alert lane: --apply files one alert per PR through slack-notify.sh (a Linear
ticket for Sana, which linear-alert-triage.py takes nightly), and never a second
for the same PR (PR #659 round 2: a line in pr-owner.log alone is read by nothing).
The alert is recorded only when the sink's own line names a ticket (round 3,
major): see outside_alert() for why exit 0 is not that proof.

A PR THE CAP LADDER OWNS IS YIELDED (ASK-3824). cap-ladder.py (com.kipi.cap-ladder,
every 2h, PR #662) is the one consumer of every cap: a capout, 3 attempts, a
paged conflict, an escalated review, a review round cap. Two writers on one PR
is how one job closes it while the other splits its ticket. So any PR
its ladder_owns() claims gets `ladder`, nothing else. Before PR #662 is in this
checkout, pr-owner yields every PR the ladder COULD own (see ladder_check).

A LIVE LANE IS NEVER CLOSED. A ticket started inside linear-sync.py's
STARTED_STALE_HOURS window, or with a live worker claim, holds its PR. Same rule
as linear-worker.sh lane_hold, same race (ASK-3826 trap 1): the orchestrator moves
a lane's ticket to In Progress by hand, and a lane reworking an old PR can go hours
before its first push.

ONE WRITER. The state file ~/.local/state/kipi/pr-owner/state.json (review attempts,
closes, fork alerts, updates and held alerts, per PR and head) is written only here, under a lock, as a temp
file plus rename. Linear writes go through linear-sync.py requeue and progress,
the same two writers wip_release uses, and a fork's one alert and a held PR's one
alert go through slack-notify.sh to alert-to-linear.py.

CHIEF'S dev/ PRS ARE OWNED HERE. LGTM is retired (ASK-5258, 2026-12-16): its routine
died with its login, and the chief dev lane's dev/<slug> PRs (opened by the lane, left
for LGTM) had no consumer, so chief PR #217 sat unreviewed from 2026-10-22 to 11-15.
No prefix filter: a dev/ head gets the same review and merge as any other.
test-pr-owner.py test_dev_prefix_pr_in_chief_is_selected holds it.

Exit: 0 clean, 2 a repo could not be read or an action failed, 3 refused, 64 usage. A paused
project and an open order that Sana was told about are clean.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPTS = Path(__file__).resolve().parent
# scripts/ -> .q-system/ -> q-system/ -> repo root. KIPI_REPO is the dispatcher's
# own name for the home checkout, so a test points both at one fixture.
# Not parents[2]: a test copy in /tmp/<dir> is two folders deep, and the import died there.
ROOT = Path(os.environ.get("KIPI_REPO") or SCRIPTS.parent.parent.parent)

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
# The outcomes that give the same answer again until the PR head or main moves.
RESTACK_FINISHED = ("ran", "conflicted", "refused")
# How often com.kipi.pr-owner runs (StartInterval in its plist template), so the line
# can say when this job looks again instead of "every hour" (ASK-7759 wave 4, finding d).
PR_OWNER_INTERVAL_S = 3600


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
    if pr is not None and is_sync_pr(pr):
        return (f"{when} and restacks a moved PR head or main; the next kipi-update.sh run rebuilds "
                f"this carry on current main")
    if pr is not None and (pr.get("branch") or "").startswith(LESSONS_PREFIX):
        return (f"{when} and restacks a moved PR head or main; the same two heads go to the 48h "
                f"age gate, which closes the PR, and lessons-daily.sh distills its sources again "
                f"from main (ASK-7491)")
    return (f"{when} and restacks only if the PR head or main moved; the trigger for the PR itself is "
            f"linear-worker.sh's rebase round, run when com.kipi.dispatch picks its ticket, at most 2 "
            f"rounds, then cap-ladder.py (com.kipi.cap-ladder) takes the cap")
QUIET_S = 12 * 3600
# A browser PR has no fleet script or session behind it, so 15 minutes after its last push is enough (ASK-3829).
BROWSER_QUIET_S = 15 * 60
ROAD_ANSWER_S = 15 * 60   # how long the road judge may take after verify ended before it is asked again (ASK-3829)
# 30 days: how long a record outlives its PR's last appearance in an open list.
# The close comment says this number in words; the contract test reads both.
KEEP_DAYS = 30
KEEP_S = KEEP_DAYS * 86400
LIST_LIMIT = 200
# ASK-3829: owed is not pruned here: that forgets a PR 30 days after it leaves the open list,
# while its repair row remains, so the same owed case would be told again.
PER_PR_MAPS = ("closed", "reviews", "outside", "updates", "held", "stall_handoffs", "orders", "road_asked")
# EXIT 9 IS THE MACHINE, NOT THE PR. pr-review-agent.sh exits 9 when no review ran
# for a reason of the machine (disk floor, GitHub unreachable, the runner out of
# usage) and says "the next run reviews it". Read as a crash, it was not asked
# again at that head, and 48h later the PR closed as "no verdict landed".
REVIEW_ENV_RC = 9
REVIEW_REFUSED_RC = 14

REVIEWER_CONTEXT = "kipi/reviewer-approved"
ROAD_FAKE = "kipi/road-fake"   # road-repair.py --look leaves it where a green kipi/road was not the judge's
ROAD_REPAIR = "kipi/road-repair"   # road-repair.py writes it before a PR goes green without an order
LEDGER = "lesson-candidates/.processed.json"
OWN_PREFIX = "sana/"
# The board's only team (audit 2026-11-08: 2382 open ASK issues). A prefix list,
# not "any WORD-123": lessons/weekly-2026-10-19 would read as WEEKLY-2026.
TEAM_KEYS = ("ASK",)
AGENT = "pr-owner"

MERGE_READY = {"CLEAN", "HAS_HOOKS", "UNSTABLE"}


def now_s() -> int:
    # A test sets the clock; the job never does.
    return int(os.environ.get("KIPI_PR_OWNER_NOW") or datetime.now(timezone.utc).timestamp())


def live_state() -> Path:
    """The job's record. Another script may read it by this name (wait-has-consumer.py)."""
    return Path.home() / ".local" / "state" / "kipi" / "pr-owner" / "state.json"


def state_path() -> Path:
    """Where this run reads and writes its record.

    THE LIVE RECORD IS ONLY FOR THE JOB'S OWN RUN. On 2026-12-24 a hand-made stand-in loaded
    this file, called act() with a record of its own, and that replaced the live one: its
    review and close records were gone. A loaded copy has to name a file.
    """
    named = os.environ.get("KIPI_PR_OWNER_STATE")
    if not named and __name__ != "__main__":
        raise SystemExit("REFUSED: pr-owner.py was loaded by another program, so it does not touch the live "
                         "record; set KIPI_PR_OWNER_STATE to a file of your own")
    return Path(named) if named else live_state()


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
PRD_ROAD = ROOT / "plugins/kipi-dsse/scripts/prd_road.py"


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
    # gh_write asks spec-merge-gate.py itself, right after this and with its own time. So the
    # hook leaves the work order to it (PR #1688 round 1).
    payload = json.dumps({"tool_name": "Bash", "cwd": str(cwd), "sender_asks_order_gate": True,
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


def tell_fake(slug, pr):
    """Switch auto merge off and send the case to Sana. False when no ticket was named, so the next hour asks again.
    road.yml's own token may not switch it off, and with it on a second fake merges in seconds (PR #1881)."""
    n, state, off = pr["number"], pr.get("state", "OPEN"), ""
    if state == "OPEN":
        rc, _, _ = run(["gh", "pr", "merge", str(n), "-R", slug, "--disable-auto"])
        off = f" Auto merge is {'off' if rc == 0 else 'not switched off, look at it'}."
    try:
        rows = gh_json(["api", f"repos/{slug}/commits/{pr['headRefOid']}/statuses?per_page=100"]) or []
    except (RuntimeError, ValueError) as exc:
        raise RuntimeError(f"GitHub did not say which check was faked.{off} {exc}") from exc
    said = [str(row.get("description") or "") for row in rows if row.get("context") == ROAD_FAKE]
    tests = [t for t in ("verify", "validate") if any(d.startswith(f"{t} is not from ") for d in said)]
    road = not said or any(not d.startswith(("verify is not from ", "validate is not from ")) for d in said)
    names, advice = " and ".join(["kipi/road"] * road + tests), "find the job that made it"
    if state == "OPEN":   # after a merge nothing is held
        advice += ", then run road.yml with ask-open" * road + ", then make a new push, which clears that test's hold" * bool(tests)
    notify = os.environ.get("KIPI_NOTIFY") or str(SCRIPTS / "slack-notify.sh")
    rc, out, _ = run(["bash", notify, (
        f"pr-owner: {slug} PR #{n} ({pr.get('url')}, {state}) had a green {names} that was not made by its own job.{off} "
        f"Decide: {advice}, or close or revert the PR, and record why on this ticket. "
        f"Dedup key {alert_ref(f'{slug}#{n}@' + pr['headRefOid'])}.")])
    return rc == 0 and bool(filed_ticket(out))


def list_repairs(slug, open_prs, apply):
    """Print and, with apply, append new road-repair sightings for open and merged PRs.
    Merged ones too: a repair can be merged between two hourly runs."""
    merged = gh_json(["pr", "list", "-R", slug, "--state", "merged", "--limit", "50", "--json",
                      "number,title,url,headRefOid,state,statusCheckRollup"]) or []
    out = state_path().with_name("road-repairs.jsonl")
    try:
        text = out.read_text()
    except FileNotFoundError:
        text = ""
    except OSError as exc:
        raise RuntimeError(f"could not read {out}: {exc}") from exc
    seen = set()
    for line in text.splitlines():
        try:
            row = json.loads(line)
            seen.add((row["repo"], row["pr"], row["head"], row.get("what")))
        except (ValueError, TypeError, KeyError):
            continue   # a line cut off by a full disk must not stop every later run

    fresh, missed = [], []
    for pr in list(open_prs) + list(merged):
        checks = pr.get("statusCheckRollup") or []
        names = {c.get("name") or c.get("context") for c in checks if isinstance(c, dict)}
        row = {"at": iso(now_s()), "repo": slug, "pr": pr["number"], "head": pr["headRefOid"],
               "state": pr.get("state", "OPEN"), "title": pr.get("title") or "",
               "url": pr.get("url") or ""}
        for mark, what in ((ROAD_REPAIR, None), (ROAD_FAKE, "fake green")):
            key = (row["repo"], row["pr"], row["head"], what)
            if mark not in names or key in seen:
                continue
            if what and apply:   # one that fails must not cost the rows and alerts of the others (PR 1900)
                try:
                    why = "" if tell_fake(slug, pr) else "its alert named no ticket"
                except RuntimeError as exc:
                    why = str(exc)
                if why:
                    missed.append(f"fake green on #{row['pr']}: {why}")
                    continue
            seen.add(key)
            fresh.append({**row, "what": what} if what else row)
            print(f"{(what or 'repair').upper()} {slug}#{row['pr']}: {row['title']}" + ("" if apply else " (dry run)"))

    try:
        if apply and fresh:
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("a") as fh:
                if text and not text.endswith("\n"):
                    fh.write("\n")
                for row in fresh:
                    fh.write(json.dumps(row, sort_keys=True) + "\n")
    except OSError as exc:
        raise RuntimeError(f"could not append {out}: {exc}") from exc
    if missed:   # last, so the run ends 2 and the rows are written all the same
        raise RuntimeError(f"asked again next hour: {'; '.join(missed)}")


def owed_orders(slug, path, state, now, apply) -> int:
    """Count unfiled alerts for merged road repairs that have no closed PRD OS order (ASK-3829)."""
    out = state_path().with_name("road-repairs.jsonl")
    try:
        text = out.read_text()
    except FileNotFoundError:
        return 0
    except OSError as exc:
        raise RuntimeError(f"could not read {out}: {exc}") from exc
    marked = {}
    for line in text.splitlines():
        try:
            row = json.loads(line)
            if row["repo"] == slug and not row.get("what"):   # a fake green has its own case, tell_fake()
                marked.setdefault(int(row["pr"]), set()).add(row["head"])
        except (ValueError, TypeError, KeyError):
            continue   # a cut-off line is no row
    failed, fetched = 0, set()

    def git(*argv, ok=(0,)):
        rc, out, err = run(["git", "-C", str(path), *argv])
        if rc not in ok:
            raise RuntimeError(" ".join((out + " " + err).split()) or f"git exited {rc}")
        return out

    for n in sorted(marked):   # one case per PR, however many heads the file holds
        key = f"{slug}#{n}"
        if key in (state.get("owed") or {}): continue   # settled before any call (ASK-3829)
        view = gh_json(["pr", "view", str(n), "-R", slug, "--json", "state,headRefOid,baseRefName"]) or {}
        current = view.get("state") if isinstance(view, dict) else "OPEN"
        if current != "MERGED":
            # Not settled: a closed PR can be reopened and merged (PR 1890 round 1).
            outcome = "closed without a merge" if current == "CLOSED" else "still open"
            print(f"OWED {key}: {outcome}" + ("" if apply else " (dry run)"))
            continue
        if view.get("headRefOid") not in marked[n]:   # its merged head has no repair mark, so it came with an order
            if apply:
                state.setdefault("owed", {})[key] = {"at": now, "head": view.get("headRefOid")}
                save_state(state_path(), state)
            print(f"OWED {key}: merged at another head than the repair" + ("" if apply else " (dry run)"))
            continue
        base = view.get("baseRefName") or "main"   # some projects have no main (ASK-8339)
        if base not in fetched:   # what origin holds and not this checkout, which may stand anywhere (ASK-3829)
            git("fetch", "-q", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}")
            fetched.add(base)
        # A line of its own: orders name other PRs in passing, and five real ones did (PR 1890 round 1).
        order, says = "", rf"^Owed for: PR #{n}([^0-9]|$)"
        for name in git("grep", "-lE", "-e", says, f"origin/{base}", "--", ".prd-os/issues/*.md", ok=(0, 1)).splitlines():
            front = git("show", name).split("---")[1:2]
            if front and re.search(r"(?m)^status:\s*closed\s*$", front[0]):
                order = Path(name).stem
        if order:
            if apply:
                state.setdefault("owed", {})[key] = {"at": now, "order": order}
                save_state(state_path(), state)
            print(f"OWED {key}: " + (f"settled by {order}" if apply else f"would settle with {order} (dry run)"))
            continue
        if not apply:
            print(f"OWED {key}: merged without a PRD OS order; would alert owner:sana (dry run)"); continue
        text = (f"pr-owner: {slug} PR #{n} (https://github.com/{slug}/pull/{n}) was merged on the repair road "
                "without a PRD OS order. owner:sana: that change still needs its red case. Bring it in a small PR and open its "
                f"order with `prd_road.py open`; the outcome begins with `Owed for: PR #{n}.` Dedup key {alert_ref(key + '/owed')}.")
        notify = os.environ.get("KIPI_NOTIFY") or str(SCRIPTS / "slack-notify.sh")
        rc, msg, err = run(["bash", notify, text])
        ticket = filed_ticket(msg) if rc == 0 else ""
        if ticket:
            state.setdefault("owed", {})[key] = {"at": now, "ticket": ticket}
            save_state(state_path(), state)
            outcome = f"alert filed on {ticket}"
        else:
            failed += 1
            outcome = f"alert did not file ({' '.join((err or msg).split())[-160:]})"
        print(f"OWED {key}: {outcome}")
    return failed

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
# The weekly cloud run of ASK-8317 opens at most one small PR on such a branch. Founder, 2027-01-01,
# "Finish it by itself": no pause and no closed ticket holds it. Nobody looks at it before the merge,
# so what that run may change is asked here of the files, not of its prompt: pages, tests and its own
# order's records. A list of what is barred missed .codex/hooks.json and reviewer-floor.sh (PR 2003 round 1).
UPKEEP_PREFIX = "upkeep/"
UPKEEP_MAY = re.compile(r"(README|SETUP)\.md|(docs|q-system/methodology)/(?!(.*/)?CLAUDE\.md$).+\.md"
                        r"|(q-system|plugins)/(.+/)?(tests?/.+|test[-_][^/]+)|\.prd-os/(issues|receipts\.d|reviews)/[^/]+")
# lessons-daily.sh opens auto/lessons-<date>-<sha>, arms auto-merge and asks for a
# review. It is the fleet's own branch too, so an approved conflicting one is
# restacked like the worker's and the updater's, not closed at the age gate.
LESSONS_PREFIX = "auto/lessons-"
REGISTRY_OWNED = (SYNC_PREFIX, OWN_PREFIX)   # what is ours in a registry repo that is no dispatch repo


def is_sync_pr(pr: dict) -> bool:
    """A skeleton-sync carry PR that kipi-update.sh opened (ASK-7575).

    WHY IT SKIPS THE 48H AGE AND THE 12H QUIET, AND HAS ITS OWN CLOSE. Both gates
    protect whoever opened a PR and still works on it. A carry is opened by a script
    that never comes back to it, so the wait was a wait on nobody. consulting #956 sat
    6 days, got REQUEST CHANGES, and closed as "no ticket named in the branch or
    title"; #1086 then waited the same 48h. Meanwhile consulting's main checkout went
    287 ahead and 130 behind, because the synced files conflict with origin until the
    carry lands. The nightly kipi-update.sh run rebuilds the head from current main, so it
    is the next actor for a red carry, plus one alert per head when the red is not only a
    conflict. When two of its runs left the head as it was, it does not come back to this
    PR: it carries to another base by then, or has nothing left to carry (brag #5 and two
    more waited for it on 65 hourly runs, ASK-8339). Such a red carry closes, branch kept,
    and the next run opens a new one if anything is left. ONCE PER HEAD: a carry that comes
    back at a head that was closed has something left and is still red, so its alert is the
    next step, and a second close would only open a third (PR #2011 round 1).
    Same repo only: a fork can name its branch kipi-sync/ too."""
    return (pr.get("branch") or "").startswith(SYNC_PREFIX) and pr.get("provenance") == ci_redrive().SAME_REPO


def sync_repos(root: Path, rows: list, targets: str) -> list:
    """[(name, path, "")] for every registry instance the dispatch set leaves out.

    ASK-7790, measured 2026-12-21: open PRs sat in 15 repos and this job read 10.
    The other 6 PRs were all kipi-update.sh's own kipi-sync/<base> PRs (5 to 6
    days old, CLEAN), opened in registry instances that are not dispatch repos,
    so no script ever reviewed or merged them. pr-owner now reads those repos
    too and owns ONLY their kipi-sync and sana/ PRs, which the fleet and its sessions
    opened (4 sana/ PRs sat there for 8 days, ASK-8339); every other PR there is
    printed as unowned, never acted on. Public registry plus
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


def pause_file(path: str, slug: str = "") -> str:
    """The .kipi-no-dispatch that holds a project off, in its path or its dispatch copy, or "".

    The home project can be paused in its dispatch copy alone (2026-12-25), so callers
    pass the slug when they know it. _run() does, and names each open PR as ready.
    """
    folders = [Path(path)] if path else []
    if slug:
        folders.append(Path.home() / ".local/state/kipi/dispatch" / slug.rsplit("/", 1)[-1])
    for folder in folders:
        marker = folder / ".kipi-no-dispatch"
        if marker.exists():
            return str(marker)
    return ""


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
    "none" makes main() ask whether the base has a tests workflow.
    """
    return approved_waits().ci_answer(rollup)


def no_workflows(slug: str, base: str) -> bool:
    """True when the base branch has no tests workflow. Raises RuntimeError when GitHub cannot say.

    Asked for a PR with no check at its head. No workflow file (brag on
    2026-11-09) means the review is the repo's one check by design, and the log
    says exactly that. A tests workflow with no check at this head means CI should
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
    return not approved_waits().has_tests(str((i or {}).get("name") or "") for i in items if isinstance(i, dict))


def ask_unread_road(slug, path, raw, state, now, apply):
    """Start the road judge again where the tests ended and no answer came. True: this run failed at it (ASK-3829).
    A project's road.yml names its own tests workflows; kipi-system's starts after any and reads verify.
    With no tests there (KIPI_ROAD_ALONE) the road workflow's own job is what ends; elsewhere that job is SKIPPED."""
    named = re.search(r"(?m)^    workflows: \[([^\]]+)\]", Path(path, ".github/workflows/road.yml").read_text(encoding="utf-8"))
    tests = {n.strip().strip("\"'") for n in named[1].split(",")} - {"**"} if named else set()
    tests, unread = tests | {"road"} if tests else {"verify"}, []
    rc, head, _ = run(["git", "-C", str(path), "symbolic-ref", "--short", "refs/remotes/origin/HEAD"])
    default = head.strip().partition("/")[2] if rc == 0 and head.strip() else "main"
    for item in raw or []:   # ask-open asks for the default branch's PRs: a stacked one would read as unread for good
        roll = item.get("statusCheckRollup") or []
        ended = [iso_s(c.get("completedAt")) for c in roll if {c.get("name"), c.get("workflowName")} & tests
                 and c.get("status") == "COMPLETED" and c.get("conclusion") != "SKIPPED"]
        answered = any({"kipi/road", "kipi/road-report"} & {c.get("name"), c.get("context")} for c in roll)
        if item.get("baseRefName") == default and not answered and any(at is not None and now - at >= ROAD_ANSWER_S for at in ended):
            unread.append(item)
    asked = state.setdefault("road_asked", {})
    again = [f"#{i['number']}" for i in unread if (asked.get(f"{slug}#{i['number']}") or {}).get("head") == i.get("headRefOid")]
    if unread:
        print(f"road judge gave no answer at {slug} {', '.join('#' + str(i['number']) for i in unread)}: "
              f"{'ask' if apply else 'would ask'} road.yml what=ask-open")
    if not unread or not apply:
        return False
    rc, out, err = run(["gh", "workflow", "run", "road.yml", "-R", slug, "-f", "what=ask-open"])
    if rc == 0:
        asked.update({f"{slug}#{i['number']}": {"head": i.get("headRefOid"), "at": now} for i in unread})
    if rc or again:
        print(f"road judge at {slug} FAILED: " + (" ".join((err or out).split())[:160] if rc else f"asked before at this head: {', '.join(again)}"))
    return bool(rc or again)


# The worker's read-only door is the one answer for a red PR on its own branch.
WORKER_SH = SCRIPTS / "linear-worker.sh"


def worker_next_actor(pr, issue):
    """(actor, why) from linear-worker.sh --next-actor, the one answer to who goes next, or None.

    "held" is a ticket the worker leaves alone. "unknown" is a read that failed there, so it is no answer."""
    rc, out, _ = run(["bash", str(WORKER_SH), "--repo", str(pr["path"]), "--next-actor", issue], timeout=300)
    actor, sep, said = (out.strip().splitlines() or [""])[-1].partition("|")
    return (actor, said) if rc == 0 and sep and actor != "unknown" else None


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


def owned_upkeep(item: dict) -> bool:
    """The weekly cloud run's own PR: its branch name, in this repo and not in a fork. A draft is still its author's."""
    return (not item.get("isDraft") and (item.get("headRefName") or "").startswith(UPKEEP_PREFIX)
            and ci_redrive().head_provenance(item) == ci_redrive().SAME_REPO)


# The judge's words for an order that is not closed. An order's name starts with its ticket (prd_split.order_id).
OPEN_ORDER = re.compile(r"\.prd-os/issues/([A-Z]+-\d+[\w.-]*)\.md reads status: (?:in-progress|open)\b")


def order_of(pr: dict, state: dict) -> dict:
    """Our record of this PR's order, or a new one for the open order the judge found.

    WHOEVER OPENED IT (ASK-8339). linear-worker.sh closes the order of a branch named sana/<ticket> and no other, and
    this file closed only what it had opened. An order a session opened on sana/<ticket>-<words> fell between: kipi-system
    #1715 and #1793 stood approved and green for 8 and 4 days, "BLOCKED", with a canceled ticket named as their mover."""
    rec = (state.get("orders") or {}).get(f"{pr['slug']}#{pr['number']}") or {}
    found = pr.get("open_order") or rec.get("order")
    if found == rec.get("order") and not (pr.get("open_order") and rec.get("sealed")):   # we closed it, and a repair opened it again
        return rec
    return {"order": found, "ticket": re.match(r"[A-Z]+-\d+", found).group(0)}


def session_branch(branch: str) -> bool:
    """A fleet script or a session opened it: its name has their prefix or a ticket. A browser's has none."""
    return branch.startswith((OWN_PREFIX, SYNC_PREFIX, LESSONS_PREFIX)) or bool(ticket_candidates(branch, ""))


def in_live_lane(pr, ticket, now) -> bool:
    """A push of ours would cross a lane's or a worker's own next push, as for update-branch (ASK-3829)."""
    # A written claim is authoritative in every Linear state, including Done:
    # the state cannot make a live or unreadable lane record safe to overwrite.
    # The no-record 24h guess is gated on a started ticket.
    return bool(ticket) and session_branch(pr["branch"]) and bool(
        ticket.get("claim") or (ticket["state_type"] == "started"
                                and now - (ticket.get("started") or 0) < ticket["lane_hours"] * 3600))


def worker_branch_issue(branch: str) -> str:
    # sana/ask-901 -> ASK-901, linear-worker.sh's rule. A lane branch
    # (sana/ask-901-slug) gives "": the worker commits only onto sana/<id>, so a
    # lane branch never asks --next-actor for that ticket.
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
        "ci": ci, "ci_names": ci_names, "rollup": raw.get("statusCheckRollup") or [],
        # GitHub names a moved file by its new path alone, so what happened to it stands before the path.
        "files": [(f.get("path") or "") if f.get("changeType") in ("ADDED", "MODIFIED") else f"{f.get('changeType')}: {f.get('path')}"
                  for f in raw.get("files") or []],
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


TICKET_Q = "query($id: String!) { issue(id: $id) { id identifier startedAt state { name type } } }"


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
    ticket_id = node.get("identifier") or ident
    # Lane records outlive Linear state transitions; an unreadable one must hold
    # a Backlog, Todo, Triage or Done ticket as well as a started one.
    worker_claim = ls.live_claim(str(worker_state_dir() / "worktrees"), ticket_id)
    lane_marker = "" if worker_claim else ls.lane_marker(ticket_id)
    claim = worker_claim or lane_marker
    return {"id": node.get("identifier") or ident, "state_type": st.get("type") or "",
            "state_name": st.get("name") or "", "started": iso_s((node.get("startedAt") or "")[:19] + "Z"),
            "claim": claim, "live_kind": "worker" if worker_claim else "lane" if lane_marker else "",
            "lane_hours": ls.STARTED_STALE_HOURS}


def resolve_ticket(pr: dict, load):
    """(ticket or None, error). The first candidate that is open or held by a lane wins, else the first one Linear knows:
    a PR that is told to name an open ticket in its title has a branch that names the closed one (ASK-8339)."""
    first = None
    for ident in ticket_candidates(pr["branch"], pr["title"]):
        try:
            t = load(ident)
        except Exception as exc:  # could not look is not "there is none"
            return None, f"Linear could not answer for {ident} ({str(exc)[:100]})"
        if t and (t.get("claim") or t["state_type"] not in ("completed", "canceled", "duplicate")):
            return t, ""
        first = first or t
    return first, ""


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
    approved, green PR that GitHub calls BLOCKED or UNKNOWN to the red close
    table. rework_gate is the repo's one reader of that field, and it calls both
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
    the PR and head, so a review that crashed and then a close that failed at one
    head filed one alert between them, and Sana's ticket named the first.
    Now the key is the action and the write that did not take: a second, different
    failure at that head files its own, and the same failure asked again files none.
    "filed" holds the few action/write pairs of the current head; a new head starts it empty.
    """
    key = f"{pr['slug']}#{pr['number']}"
    tag = f"{d['action']}/{write or '?'}"
    rec = (state.get("held") or {}).get(key) or {}
    filed = dict(rec.get("filed") or {}) if rec.get("head") == pr["head"] else {}
    if tag in filed:
        return f"its alert {filed[tag] or '?'} is filed for this write ({write}) at this head already"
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


# ---------------------------------------------------------------- the decision

def restack_done(pr: dict, state: dict) -> bool:
    """This PR's restack already gave its answer: the red table and the age gate have it now.

    The restack gate in decide() stands before both, and act() does not repeat a finished
    restack, so without this an approved conflicting PR printed "NOT DONE, not run again"
    every hour for ever. #1531 found it for the lessons branches (nothing distilled while
    their PR was open, ASK-7491); the worker's and the updater's had the same hole.
    A moved base tip or PR head is a different merge and is tried, except after
    RESTACK_MAX_REFUSED refused pushes: act() tries no head after those.

    "Base tip" is pr["base_now"], the live origin tip _run reads with remote_tip,
    the same reader act() records into state["restacks"][key]["main"]. gh's
    baseRefOid is a snapshot on the PR record and can lag the real base by hours
    (measured on PR #1424), so comparing it with act()'s live record made this
    False on every run and left the nightly restack loop in place.
    """
    prior = (state.get("restacks") or {}).get(f"{pr['slug']}#{pr['number']}") or {}
    outcome = prior.get("outcome")
    if outcome == "refused" and int(prior.get("refusals") or 0) >= RESTACK_MAX_REFUSED:
        return True
    if outcome not in RESTACK_FINISHED or prior.get("head") != pr.get("head"):
        return False
    was, now_tip = prior.get("main") or "", pr.get("base_now") or ""
    if not was:
        return False
    return not now_tip or was == now_tip


_GIT_COMMON = {}


def _git_common(path):
    path = os.path.realpath(path)
    if path not in _GIT_COMMON:
        try:
            p = subprocess.run(["git", "-C", path, "rev-parse", "--git-common-dir"], capture_output=True, text=True, timeout=5)
            out = p.stdout.strip() if p.returncode == 0 else ""
            _GIT_COMMON[path] = os.path.realpath(os.path.join(path, out)) if out else ""
        except (OSError, subprocess.TimeoutExpired):
            _GIT_COMMON[path] = ""
    return _GIT_COMMON[path]

def _same_review_repo(pr, repo):
    if not repo: return False   # no --repo means an unknowable cwd, not this PR in every repository
    mine = _git_common(pr.get("path") or "")
    return os.path.realpath(repo) == os.path.realpath(pr.get("path") or "") or bool(mine and mine == _git_common(repo))

def review_running(pr: dict) -> bool:
    """This PR's reviewer in this repo; an unreadable ps raises instead of answering live."""
    table = ci_redrive().process_table()
    if table is None: raise RuntimeError("could not read the process table")
    for row in table.splitlines():
        try:
            argv = shlex.split(row)
        except ValueError:
            argv = row.split()   # ps prints raw prompts: another process's apostrophe is not a parse failure
        for at, word in enumerate(argv[:-1]):
            if os.path.basename(word) != "pr-review-agent.sh" or argv[at + 1] != str(pr["number"]):
                continue
            args = argv[at + 2:]
            repo = next((args[j + 1] if a == "--repo" and j + 1 < len(args) else a[7:] for j, a in enumerate(args)
                         if a == "--repo" or a.startswith("--repo=")), "")
            if not repo:
                marker = "/q-system/.q-system/scripts/"
                repo = word.split(marker, 1)[0] if marker in word else "" if os.path.isabs(word) else str(ROOT)
            if _same_review_repo(pr, repo): return True
    return False

def owner_next_text(d: dict | None = None) -> str:
    d = d or {}
    return f"owner={d.get('owner') or 'UNKNOWN'}; next step={d.get('next') or d.get('reason') or 'read it again next run'}"


def live_ticket(pr):
    ls = linear_sync()
    for ident in ticket_candidates(pr.get("branch") or "", pr.get("title") or ""):
        worker = ls.live_claim(str(worker_state_dir() / "worktrees"), ident)
        lane = "" if worker else ls.lane_marker(ident)
        if worker or lane: return {"id": ident, "claim": worker or lane, "live_kind": "worker" if worker else "lane"}


def decide(pr: dict, now: int, state: dict, load_ticket, review_left: int, skip=()) -> dict:
    """Keep the action gates in their old order, then overlay live ownership.
    A RUNNING REVIEW OWNS its PR. A LIVE LANE MARKER OWNS its PR while that marker is live.
    A LIVE WORKER CLAIM OWNS its PR while the claim is live.
    """
    key = f"{pr['slug']}#{pr['number']}"
    skipped = key in skip or f"{pr['slug'].split('/')[-1]}#{pr['number']}" in skip
    cache = {}

    def cached_ticket(ident):
        if ident not in cache: cache[ident] = load_ticket(ident)
        return cache[ident]

    d = _decide_action(pr, now, state, cached_ticket, review_left, skip)
    if pr.get("provenance") == ci_redrive().SAME_REPO and not skipped and not pr.get("ladder") and d["action"] not in ("hold", "reopened"):
        try:
            ticket, base_reason, running = d.get("ticket") or {}, d["reason"], review_running(pr)
            if not running and not ticket.get("claim"): ticket = live_ticket(pr) or ticket
            claim = ticket.get("claim") or ""
            kind = "reviewer" if running else ticket.get("live_kind") or ("lane" if "lane marker" in claim else "worker" if claim else "")
            if kind:
                why = "a review of this PR is running now" if running else f"{ticket['id']} has {claim}"
                nxt = (f"pr-review-agent.sh finishes the running review of PR #{pr['number']}; pr-owner starts no second review" if running
                       else f"{kind} {ticket['id']} continues; pr-owner writes nothing "  # while that marker is live / while the claim is live
                            + ("while that marker is live" if kind == "lane" else "while the claim is live"))
                d = {"action": "wait", "ticket": ticket, "owner": kind, "reason": base_reason + "; " + why, "next": nxt}
        except (OSError, RuntimeError, ValueError) as exc:
            d = {"action": "hold", "reason": f"live ownership could not be read ({exc})"}
    if pr.get("ladder"):
        d["owner"], d["next"] = "cap-ladder", "cap-ladder.py takes it, pr-owner writes nothing"
    elif not d.get("owner"):
        d["owner"] = "UNKNOWN" if d["action"] in ("hold", "skip") else "NOBODY"
        if d.get("mover"): d["next"] = f"{d['mover']}: {d['reason']}"
        elif d["action"] in WRITES: d["next"] = f"pr-owner {d['action']}: {d['reason']}"
        elif d["action"] in ("hold", "skip"): d["next"] = f"repair the unreadable signal or let --skip end; pr-owner retries next run; {d['reason']}"
        else: d["next"] = f"com.kipi.pr-owner re-reads live ownership signals next run; {d['reason']}"
    return d

def _decide_action(pr: dict, now: int, state: dict, load_ticket, review_left: int, skip=()) -> dict:
    """Decide one open PR's action; only load_ticket and the read-only worker door are external.

    Returns {"action", "reason", "ticket"?, "held"?, "held_write"?}. "held" names a write
    of ours at this head that did not take; main() counts it failed and files its alert.
    "held_write" names that write by the name act() gives its failure, so a review that
    crashed and then gave no verdict is one alert, not two. Actions: skip, reopened, young, wait, outside,
    outside-filed, ladder, hold, sync-red, restack, take-in, seal, merge, update, review, close-superseded,
    close-requeue, close-comment.
    """
    key = f"{pr['slug']}#{pr['number']}"
    if key in skip or f"{pr['slug'].split('/')[-1]}#{pr['number']}" in skip:
        return {"action": "skip", "reason": "named by --skip"}
    # A REOPEN IS THE UNDO (PR #659 round 6, major). The close comment says
    # "Reopen this PR to undo", and state["closed"] was written and never read,
    # so the next hourly run closed a reopened PR again at the same head. A PR
    # open at the head pr-owner closed it at was reopened on purpose, by whoever
    # reopened it; it is theirs until a new push, then it is decided again.
    shut = (state.get("closed") or {}).get(key) or {}
    if shut.get("head") and shut["head"] == pr["head"]:
        return {"action": "reopened",
                "reason": f"pr-owner closed it at {pr['head'][:8]} at {iso(shut['at'])} and it was reopened; "
                          f"a reopen is the undo, so pr-owner leaves it until a new push"}
    # APPROVED, ARMED AND CONFLICTING GETS RESTACKED, YOUNG OR NOT (ASK-7759). Such a PR
    # needs one thing, origin/main merged in, and the age gate below made it wait 48h for
    # it: on 2026-12-21 #1306 and #1308 sat CONFLICTING with an APPROVE at the head and
    # auto-merge armed, and pr-restack.py, run by hand, printed "restacked 2, conflicted 0"
    # and both went MERGEABLE. The approval is the verdict record at THIS head, read by the
    # one shared reader. Not a fork, whose branch is never ours to push; not a PR the cap
    # ladder owns. act() never repeats a restack on the same PR head and main tip.
    # ONLY A BRANCH THE FLEET OPENED (ASK-7759 wave 4, finding b). This gate runs before
    # the 48h write gate, so without it a same-repo human
    # branch (assaf/site-copy, 3h old, a fleet APPROVE at its head, armed) got a merge
    # pushed onto it inside its 48-hour write gate. Restack eligibility is the branch
    # name, the worker's own rule (OWN_PREFIX, linear-worker.sh), the updater's (SYNC_PREFIX)
    # and the lessons publisher's (LESSONS_PREFIX, lessons-daily.sh):
    # the head ref is set by whoever pushed the branch, while a title or a ticket id in
    # it can be typed onto any PR by anyone who can edit it. A PR whose restack already
    # gave its answer falls through (restack_done).
    if (pr.get("armed") and pr["mergeable"] == "CONFLICTING" and not pr["draft"]
            and not pr.get("ladder") and pr.get("provenance") == ci_redrive().SAME_REPO
            and (pr.get("branch") or "").startswith((OWN_PREFIX, SYNC_PREFIX, LESSONS_PREFIX))
            and not restack_done(pr, state)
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
    quiet = now - (pr["pushed"] or pr["created"] or now)
    # The take-in alone passes a browser PR's age gates, after 15 quiet minutes (ASK-3829). The merge
    # state is not asked: with kipi/road required, an approved PR without an order reads BLOCKED for good.
    # `own` answers where the judge was not asked, and in wait-has-consumer.py (PR 1891 round 1).
    own = order_of(pr, state)
    ended = own.get("head") == pr["head"]
    upkeep = pr["branch"].startswith(UPKEEP_PREFIX)
    files = pr.get("files") or []   # gh gives the first 100 and no word about the rest
    barred = upkeep and ("a file list nobody read whole" if not 0 < len(files) < 100 else
                         next((f for f in files if not UPKEEP_MAY.fullmatch(f)), ""))
    fit = (not barred and not pr["draft"] and pr["mergeable"] == "MERGEABLE"
           and (pr["ci"] == "green" or (pr["ci"] == "none" and pr.get("no_ci") is True))
           and pr.get("reviewer", ("unreviewed", ""))[0] in ("unreviewed", "approved"))
    # After a close the judge's answer of this hour counts, not our record: that would close a PR which GitHub lets through by now.
    judge_no = (fit and pr["merge_state"] == "BLOCKED" and pr.get("reviewer", ("unreviewed", ""))[0] == "approved"
                and pr.get("judge_no"))
    take_in = judge_no or fit and pr.get("no_order", own.get("error") and not own.get("sealed") if ended
                                        else own.get("commented") and not own.get("order"))
    browser = take_in and not session_branch(pr["branch"]) and quiet >= BROWSER_QUIET_S
    # Our own push is the last one: a review that broke off is asked again now, not after 48 hours. Red stays its author's.
    # A repair on a browser PR with our order needs no more quiet than its first push did.
    browser = browser or (fit and own.get("order") and (ended or quiet >= BROWSER_QUIET_S and not session_branch(pr["branch"])))
    # Whoever opened an order closes it. What comes on top of the close, like a merge of main, is the merge gate's to judge.
    seal = (fit and own.get("order") and pr.get("reviewer", ("unreviewed", ""))[0] == "approved" and not own.get("sealed")
            and not (ended and own.get("error")) and pr.get("provenance") == ci_redrive().SAME_REPO)
    if age < AGE_S and not sync and not browser and not seal:
        return {"action": "young", "reason": f"open {hours(age)}, under the {hours(AGE_S)} age; this write is deferred, and its owner comes only from live signals"}
    if quiet < QUIET_S and not sync and not browser and not seal:
        return {"action": "wait", "reason": f"pushed {hours(quiet)} ago, under {hours(QUIET_S)} of quiet; the quiet window defers writes and names no owner"}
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
            if ident:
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
    kept = aw.waits_on(rec, pr["head"], pr["mergeable"], ci_now, draft=pr["draft"],
                       rollup=pr.get("rollup"), auto_merge=pr.get("armed"))

    lv = pr.get("lessons")
    if lv and lv["batch"] and lv["on_base"] == lv["batch"] and not kept:
        return {"action": "close-superseded",
                "reason": f"every entry this batch adds to {LEDGER} is already on {pr['base']} ({lv['on_base']} of {lv['batch']})"}

    if pr["mergeable"] == "UNKNOWN":
        return {"action": "wait", "reason": "GitHub has not computed mergeability yet"}
    if pr["ci"] == "running":
        return {"action": "wait", "reason": "checks still running: " + ", ".join(pr["ci_names"][:4])}
    # NO CHECK IS NOT GREEN (see ci_state). main() reads the base's workflow files
    # for a "none" PR; without that read there is nothing true to say about its CI.
    no_ci = pr.get("no_ci")
    if pr["ci"] == "none" and no_ci is None:
        return {"action": "hold",
                "reason": f"no CI check at this head, and pr-owner could not tell whether {pr['base']} has a tests workflow"}
    ci_ok = pr["ci"] == "green" or (pr["ci"] == "none" and no_ci is True)
    ci_said = ("CI green" if pr["ci"] == "green"
               else f"no CI check at this head and no workflow file with tests on {pr['base']}, so the review is this repo's one check")
    if seal:
        ticket, err = resolve_ticket(pr, load_ticket)
        if err:
            return {"action": "hold", "reason": err}
        if in_live_lane(pr, ticket, now):
            return {"action": "wait", "ticket": ticket, "reason": f"{own['order']} is ready to close, but {ticket['id']} is in a live lane"}
        if own.get("light") == pr["head"] and own.get("full") != pr["head"]:
            if review_left <= 0:
                return {"action": "wait", "ticket": ticket, "reason": "its approval came without a model, but this run's one review is spent"}
            return {"action": "review", "full": True, "reason": "its approval came without a model, so one full read before the close"}
        return {"action": "seal", "reason": f"approved with its open order {own['order']}; seal it, push and review the new head"}
    if take_in:
        ticket, err = resolve_ticket(pr, load_ticket)
        if err:
            return {"action": "hold", "reason": err}
        no_open = not ticket or (not upkeep and ticket["state_type"] in ("completed", "canceled", "duplicate"))
        # A PR that was told what its order lacks closes 48 hours later, branch kept, and its open ticket goes back to the
        # queue. Waiting for a push had no end: nobody pushes to a weekly run's PR again (PR 2003 round 3), and a session
        # is gone as well (ASK-8339). A live lane is somebody who still may (PR 2005 round 1).
        told = ("wait" if now - own.get("at", now) < AGE_S or in_live_lane(pr, ticket, now)
                else "close-comment" if upkeep or no_open else "close-requeue")
        if ended and (own.get("error") or not judge_no):
            return {"action": told, "ticket": ticket,
                    "reason": f"order take-in already ended at this head: {own.get('error') or own.get('order')}"}
        if judge_no and in_live_lane(pr, ticket, now):
            return {"action": "wait", "ticket": ticket, "reason": f"{judge_no}, but {ticket['id']} is in a live lane"}
        if judge_no:
            body = (f"pr-owner (ASK-8339): this PR is approved and its order is closed, but it cannot merge: {judge_no}\n\n"
                    "Push a repair, with an open order for what it changes, and it is asked again. Without a push this PR closes in 48 hours.")
            return {"action": "take-in", "ticket": ticket, "comment": body, "judge_no": judge_no, "reason": judge_no}
        if no_open:
            found = f" Found {ticket['id']}, but it is closed ({ticket['state_name'] or ticket['state_type']})." if ticket else ""
            body = ("pr-owner (ASK-3829): this PR needs an open Linear ticket named in its title, like (ASK-123), before pr-owner can open its PRD OS order." + found)
            if own.get("commented"):
                return {"action": told, "ticket": ticket, "reason": body + " The PR was told already."}
            return {"action": "take-in", "ticket": ticket, "comment": body, "reason": body}
        if in_live_lane(pr, ticket, now):
            return {"action": "wait", "ticket": ticket, "reason": f"no order of its own, but {ticket['id']} is in a live lane"}
        if review_left <= 0:
            return {"action": "wait", "ticket": ticket, "reason": "no order of its own, but this run's one review is spent"}
        return {"action": "take-in", "ticket": ticket, "reason": f"no order of its own; open {ticket['id']}-pr{pr['number']} from this diff, then review its new head"}
    if (rv == "approved" and ci_ok and pr["mergeable"] == "MERGEABLE"
            and pr["merge_state"] in MERGE_READY and not pr["draft"] and not barred):
        return {"action": "merge", "reason": f"approved ({rv_desc}), {ci_said}, mergeable, merge state {pr['merge_state']}"}
    if rv == "pending":
        return {"action": "wait", "reason": f"reviewer status pending: {rv_desc}"}

    red = []
    if pr["draft"]:
        red.append("draft")
    if barred:
        red.append(f"a weekly upkeep PR may not change {barred}")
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
            return {"action": "wait",
                    "reason": f"approved and {ci_said}, but GitHub says merge state {pr['merge_state']}; "
                              f"pr-verdict-lib.sh rework_gate calls that terminal, so it is never closed for it. "
                              f"pr-owner reads it again next hour, and stall-check.py flags it when that changes nothing"}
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
            if now - past.get("at", now) < AGE_S:
                return {"action": "wait", "reason": f"a review was asked at this head at {iso(past['at'])}; waiting for its verdict"}
            # A review that crashed or did not land is a write of ours (HELD IS
            # NOT RED). It went to the red table, and a green PR closed 48h later.
            held = f"a review was asked at this head at {iso(past['at'])} and no verdict landed; asked again"
        if review_left <= 0:
            return {"action": "wait", "reason": (f"{held}, but " if held else "")
                    + f"{ci_said} and never reviewed; this run's one review is spent"}
        return {"action": "review", "held": held, "held_write": "review",
                "reason": held or f"{ci_said}, no reviewer verdict at this head"}
    if kept and not behind and not barred:
        # BEHIND still goes on to update-branch below: that is a move, not a close.
        return {"action": "wait", "reason": f"PR #{pr['number']} waits on GitHub: {kept}; pr-owner closes "
                                            f"no PR that is approved at its head"}
    why = "; ".join(red) if red else f"approved, {ci_said}, conflict-free, BEHIND {pr['base']}"
    word = "behind" if behind else "red"
    if sync and red:  # red and `behind` cannot both hold: see where behind is set
        # Before the ticket table: it has no ticket, and "no ticket" there is a close.
        nxt = "the next kipi-update.sh run rebuilds the carry on current main"
        closed_here = any(k.startswith(f"{pr['slug']}#") and r.get("head") == pr["head"]
                          for k, r in (state.get("closed") or {}).items())
        if min(age, quiet) >= AGE_S and not closed_here:
            return {"action": "close-superseded", "reason": f"sync carry: {why}; no kipi-update.sh run moved it for "
                                                            f"{hours(quiet)}, and the next one opens a new carry if anything is left"}
        if red == ["conflicts with " + pr["base"]]:
            return {"action": "wait", "reason": f"sync carry: {why}; {nxt}"}
        return {"action": "sync-red", "reason": f"sync carry: {why}; {nxt}"}

    # A BEHIND PR READS ITS TICKET TOO (PR #693 round 1, minor, kept on purpose).
    # update-branch writes a commit onto the PR's branch, and a lane inside its
    # window may be working that branch, so the lane hold below applies to it.
    # With Linear down that hold cannot be asked, and could not look is not
    # "there is none", so the PR holds and the run exits 2, as every red PR does.
    ticket, err = resolve_ticket(pr, load_ticket)
    if err:
        return {"action": "hold", "reason": err}
    open_ticket = bool(ticket) and ticket["state_type"] not in ("completed", "canceled")
    # The close table respects a claim even after its ticket is Done.
    if ticket and ticket.get("claim"):
        return {"action": "wait", "ticket": ticket, "reason": f"{word} ({why}), but {ticket['id']} has {ticket['claim']}"}
    if open_ticket and ticket["state_type"] == "started":
        lane_s = ticket["lane_hours"] * 3600
        if ticket.get("started") and now - ticket["started"] < lane_s:
            return {"action": "wait", "ticket": ticket,
                    "reason": f"{word} ({why}), but {ticket['id']} started {hours(now - ticket['started'])} ago, inside the {ticket['lane_hours']}h lane window"}
    if behind:
        more = held or why_more
        return {"action": "update", "ticket": ticket, "held": held, "held_write": "update-branch",
                "reason": f"{why}; {more}" if more else why}
    if open_ticket:
        if worker_branch_issue(pr["branch"]) == ticket["id"]:
            # NO CLOCK OF OUR OWN (ASK-3829): it closed chief #1118, which no worker had been offered.
            nxt = worker_next_actor(pr, ticket["id"])
            if nxt is None:
                return {"action": "hold", "ticket": ticket,
                        "reason": f"{why}; linear-worker.sh --next-actor gave no answer for {ticket['id']}"}
            actor, said = nxt
            if actor != "held":
                return {"action": "wait", "ticket": ticket, "mover": actor, "reason": f"{why}; next is {actor}: {said}"}
            return {"action": "wait" if quiet < 2 * AGE_S else "close-requeue", "ticket": ticket,
                    "reason": f"{why}; the worker leaves {ticket['id']} alone: {said}; "
                              f"the PR closes with its branch kept after {hours(2 * AGE_S)} without a push"}
        return {"action": "close-requeue", "ticket": ticket, "reason": f"{why}; {ticket['id']} is open, on another branch"}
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
        # An unreadable state file would forget every close and review record.
        raise SystemExit(f"REFUSED: state file {path} is unreadable ({exc}); not running on a blank memory")


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)


def prune_state(state: dict, listed: dict, now: int) -> int:
    """Drop per-PR records whose PR left its repo's open list 30 days ago. Returns how many.

    THE STATE FILE STAYS BOUNDED (ASK-4099). Every map here gained a key per PR
    and kept it for good, so the file grew with every PR the fleet ever had.
    A record is dropped when its repo was listed in full this run,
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
    """Requeue a started ticket, else post a note; return both write results.

    A successful requeue includes the resume line, so it is also the note. If the
    requeue fails, still post that line as a progress note and report both results:
    close-requeue needs the note even when its run must fail for the requeue.
    """
    sync = str(SCRIPTS / "linear-sync.py")
    requeued, lost = None, ""
    if ticket["state_type"] == "started":
        rc, out, err = run([sys.executable, sync, "requeue", ticket["id"], "--exit", AGENT,
                            "--why", line, "--agent", AGENT])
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

# ASK-3829; founder 2026-12-28: a stuck ticket is ready when its project starts.
ORDER_OPEN_RE = re.compile(
    r"spec-merge-gate: REFUSED PR #\d+ at [^:]+: (?:\.prd-os/issues/[^;]+?\.md reads status: (?:in-progress|open)(?:; )?)+"
    r"\.(?: Close the spec .*)?")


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
        detail = " ".join((err or out).split())
        if ORDER_OPEN_RE.fullmatch(detail):
            return False, (f"not merged, its PRD OS order is open: {detail[:240]}; "
                           "whoever built the PR closes it with prd_road.py seal")
        return False, f"merge failed: {detail[:200]}"
    try:
        after = view("state,autoMergeRequest")
    except (RuntimeError, ValueError) as exc:
        return False, f"the merge exited 0 but its read-back failed ({exc})"
    if after.get("state") == "MERGED":
        return True, "merged"
    if after.get("autoMergeRequest"):
        return True, "auto-merge armed; GitHub merges it when its required checks pass"
    return False, f"gh exited 0, but the PR is neither merged nor armed (state {after.get('state') or '?'})"


STALL_CONSUMER = "pr-owner.py (com.kipi.pr-owner)"


def record_stall_action(pr: dict, action: str):
    item = f"{pr['slug']}#{pr['number']}"
    return run([sys.executable, str(SCRIPTS / "stall-check.py"), "record",
                "--item", item, "--consumer", STALL_CONSUMER, "--action", action])


def open_an_order(pr, ticket):
    """Open, verify and push one order made from the PR's diff. (detail, new head or "" when the change is at fault).
    Every argv is fixed, and title and body reach none: an outsider's text is data (ASK-3829)."""
    n, head, branch, base = str(pr["number"]), pr["head"], pr["branch"], pr["base"]
    order = f"{ticket['id']}-pr{n}"
    box = state_path().parent / "orders" / f"{pr['slug'].replace('/', '_')}-pr-{n}"
    with own_tree(pr) as (tree, git):
        shutil.rmtree(box, ignore_errors=True)   # a pass that died half way left its order loaded here
        box.mkdir(parents=True)
        start = git(tree, "merge-base", head, f"refs/remotes/origin/{base}")
        for verb, more in (("open", ["--from-diff", start]), ("verify", [])):
            rc, why = road_answer(verb, ticket["id"], order, tree, box, more)
            if rc:
                return why, ""
        git(tree, "add", "--", f".prd-os/issues/{order}.md")
        git(tree, "commit", "-q", "-m", f"Order opened: {order} ({ticket['id']})")
        git(tree, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return f"opened and verified {order}", git(tree, "rev-parse", "HEAD")


@contextlib.contextmanager
def own_tree(pr):
    """ASK-3829: a head-bound worktree and its fixed-argv git runner."""
    head, branch, base = pr["head"], pr["branch"], pr["base"]
    tree = Path(tempfile.mkdtemp(prefix="pr-owner-order-"), "tree")

    def git(where, *argv):
        rc, out, err = run(["git", "-C", str(where), *argv], timeout=300)
        if rc:
            raise RuntimeError(f"git {argv[0]} exited {rc}: {' '.join((err or out).split())[-200:]}")
        return out.strip()

    try:
        git(pr["path"], "fetch", "-q", "origin", *(f"+refs/heads/{b}:refs/remotes/origin/{b}" for b in (base, branch)))
        tip = git(pr["path"], "rev-parse", f"refs/remotes/origin/{branch}")
        if tip != head:
            raise RuntimeError(f"a push came in: {branch} is at {tip[:8]}, not {head[:8]}")
        git(pr["path"], "worktree", "add", "-q", "--detach", str(tree), head)
        yield tree, git
    finally:
        run(["git", "-C", pr["path"], "worktree", "remove", "--force", str(tree)])
        shutil.rmtree(tree.parent, ignore_errors=True)


def issue_runner():
    """The runner's own scope rule, imported and not copied (ASK-8339)."""
    spec = importlib.util.spec_from_file_location("issue_runner", ROOT / "plugins/kipi-dsse/scripts/issue_runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def checks_env():
    """This environment with the python3 that has pytest in front. An order's checks say `python3 -m pytest`, and the
    plist's login shell puts /usr/bin first, whose python3 has none: two green changes were told they fail (ASK-8339)."""
    path = os.environ.get("PATH", "")
    for d in path.split(os.pathsep):
        if os.access(Path(d, "python3"), os.X_OK) and run([str(Path(d, "python3")), "-c", "import pytest"])[0] == 0:
            return {**os.environ, "PATH": d + os.pathsep + path}
    raise RuntimeError("no python3 on the PATH has pytest, so no order's check can run on this machine")


def road_answer(verb, ticket, order, tree, box, more=()):
    """(0, 2 for an approval without a model or 3 for a refusal, why). Every other answer raises (ASK-3829)."""
    rc, out, err = run([sys.executable, str(PRD_ROAD), verb, ticket, "--order", order, "--repo-root",
                        str(tree), "--state-dir", str(box), *more], timeout=1800, cwd=str(tree), env=checks_env())
    try:
        why = str(json.loads(out.strip().splitlines()[-1]).get("why") or "")
    except (ValueError, IndexError, AttributeError):
        why = " ".join((err or out).split())[-200:]
    if rc not in (0, 3) and not (rc == 2 and "no model review ran" in why):
        raise RuntimeError(f"prd_road.py {verb} exited {rc}: {why[:200]}")
    return rc, why.replace(str(tree), ".").replace(str(Path.home()), "~")[:400]   # for a public PR: no path of this machine


def scope_answer(pr, order, tree, git):
    """(3, why) when the PR changes a file that none of its orders allows, else (0, "").

    `verify` counts from the commit the order was loaded at, and a load at a moved head counts from that head: a repair
    outside the order was closed here, and the judge then said no with no order left open (PR 2005 round 3). So the
    whole change is asked, from where it left its base, and every order on the branch, for the judge takes any of them."""
    ir = issue_runner()
    start = git(tree, "merge-base", "HEAD", f"refs/remotes/origin/{pr['base']}")
    orders = {f".prd-os/issues/{order}.md", *git(tree, "diff", "--name-only", "--diff-filter=d", start, "HEAD", "--", ".prd-os/issues").splitlines()}
    scopes = [ir._parse_frontmatter((tree / name).read_text()) for name in orders]
    stray = set.intersection(*(set(ir._out_of_scope(ir.Paths(tree), {
        "scope_base": {"sha": start}, **{f"{k}_snapshot": fm.get(k) for k in ("allowed_files", "disallowed_files")}})) for fm in scopes))
    return (3, f"outside the allowed files of its order: {', '.join(sorted(stray))}"[:400]) if stray else (0, "")


def seal_an_order(pr, state, now):
    """ASK-3829: ask the scope, verify a moved head, seal, push, and review."""
    slug, n, head = pr["slug"], str(pr["number"]), pr["head"]
    key, rec = f"{slug}#{n}", order_of(pr, state)
    box = state_path().parent / "orders" / f"{slug.replace('/', '_')}-pr-{n}"
    verbs = ["seal"]
    if rec.get("head") != head:   # not loaded at this head: somebody else opened it, or a repair may have amended it (PR 2005 round 2)
        verbs = ["open", "verify", "seal"]
        shutil.rmtree(box, ignore_errors=True)
        box.mkdir(parents=True)

    def keep(**new):
        state.setdefault("orders", {})[key] = {**rec, **new, "at": now}
        save_state(state_path(), state)

    try:
        with own_tree(pr) as (tree, git):
            if re.search(r"(?m)^status:\s*closed\b", (tree / f".prd-os/issues/{rec['order']}.md").read_text()):
                keep(head=head, sealed=head, error="")   # by hand, or by a pass that died after its push
                return True, f"{rec['order']} is closed on the branch already; the merge is next", "", True
            for verb in ["scope", *verbs]:
                rc, why = scope_answer(pr, rec["order"], tree, git) if verb == "scope" else road_answer(
                    verb, rec["ticket"], rec["order"], tree, box, ["--pr", n, "--repo", slug] if verb == "seal" else [])
                if rc == 2:
                    if rec.get("full") == head:
                        return False, "seal found no model review after the full read at this head", "seal", False
                    keep(head=head, light=head, error="")
                    return True, "its approval came without a model; the next run asks one full read", "", True
                if rc == 3:
                    body = f"pr-owner (ASK-3829): the order check stopped this change: {why}\n\nPush a repair and it is asked again."
                    rc, out, err = gh_write(["pr", "comment", n, "-R", slug, "--body", body])
                    if rc:
                        return False, f"comment failed: {' '.join((err or out).split())[:160]}", "seal", False
                    keep(head=head, error=why)
                    return True, "the PR was told why its order is open", "", True
            git(tree, "push", "-q", "origin", f"HEAD:refs/heads/{pr['branch']}")
            new_head = git(tree, "rev-parse", "HEAD")
    except (OSError, RuntimeError, ValueError) as exc:   # ValueError: an order nobody can parse
        return False, str(exc), "seal", False
    keep(head=new_head, sealed=new_head, error="")
    return _act({**pr, "head": new_head}, {"action": "review", "reason": f"{rec['order']} is sealed"}, state, now)


def _act(pr: dict, d: dict, state: dict, now: int) -> tuple[bool, str, str, bool]:
    """Apply one decision. (ok, what happened, the write that did not take or "", fresh action).

    The fourth value is the stall-check gate: an ok result can be a deduplicated
    alert or a restack the same-heads rule did not run, and neither is a consumer
    action (ASK-8115 review).
    """
    state_path()        # refuses a loaded copy here, before a comment or a requeue, not at the first save
    slug, n, head, branch = pr["slug"], str(pr["number"]), pr["head"], pr["branch"]
    key = f"{slug}#{n}"
    short = head[:8]
    if d["action"] == "take-in":
        # A machine fault gets no record, so the next run asks again and its alert tells it.
        rec, body, new_head = dict((state.get("orders") or {}).get(key) or {}), d.get("comment"), ""
        if not body:
            try:
                what, new_head = open_an_order(pr, d["ticket"])
            except (OSError, RuntimeError) as exc:
                return False, str(exc), "take-in", False
            at_fault = not new_head
            rec.update(head=new_head or head, order="" if at_fault else f"{d['ticket']['id']}-pr{n}",
                       ticket=d["ticket"]["id"], error=what if at_fault else "")
            body = (f"pr-owner (ASK-3829): this change got no work order, so it cannot merge yet: {what}\n\n"
                    f"Push a repair and it is asked again.") if at_fault else ""
        elif d.get("judge_no"):
            rec.update(head=head, sealed=head, error=d["judge_no"])   # told at this head; `sealed`: the judge is asked again each hour
        else:
            rec["commented"] = True
        if body:
            rc, out, err = gh_write(["pr", "comment", n, "-R", slug, "--body", body])
            if rc:
                return False, f"comment failed: {' '.join((err or out).split())[:160]}", "take-in", False
        state.setdefault("orders", {})[key] = {**rec, "at": now}
        save_state(state_path(), state)
        if not new_head:
            return True, "the PR was told what is missing", "", True
        return _act({**pr, "head": new_head}, {"action": "review", "reason": f"{rec['order']} is pushed"}, state, now)
    if d["action"] == "seal":
        return seal_an_order(pr, state, now)
    if d["action"] == "outside":
        notify = os.environ.get("KIPI_NOTIFY") or str(SCRIPTS / "slack-notify.sh")
        rc, out, err = run(["bash", notify, outside_alert(pr, d["reason"])])
        if rc != 0:
            return False, f"alert did not file: {' '.join((err or out).split())[-160:]}", "alert", False
        ident = filed_ticket(out)
        if not ident:
            return False, (f"the alert sink exited 0 but named no ticket "
                           f"({' '.join((out or err).split())[-160:]}); not recorded, the next hourly run asks again"), "alert", False
        state.setdefault("outside", {})[key] = {"head": head, "at": now, "ticket": ident}
        save_state(state_path(), state)
        return True, f"alert filed on {ident} (once per PR)", "", True
    if d["action"] == "sync-red":
        tag = "sync-red/sync-red"
        prior = (state.get("held") or {}).get(key) or {}
        already = prior.get("head") == head and tag in (prior.get("filed") or {})
        what = held_alert(pr, d, d["reason"], "sync-red", state, now)
        filed = ((state.get("held") or {}).get(key) or {})
        ok = filed.get("head") == head and tag in (filed.get("filed") or {})
        return ok, what, "" if ok else "alert", ok and not already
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
        if (outcome in RESTACK_FINISHED and prior.get("head") == head
                and tip and prior.get("main") == tip):
            state.setdefault("restacks", {})[key] = {**prior, "at": now}
            save_state(state_path(), state)
            said = {"conflicted": "conflicted", "refused": f"was refused ({prior.get('why') or 'no reason printed'})",
                    "ran": "ran and left it CONFLICTING"}.get(outcome, outcome)
            return True, (f"NOT DONE, not run again: the restack at {iso(prior.get('at') or now)} {said} and "
                          f"neither head moved (PR {short}, {base} {tip[:8]}); {nxt}"), \
                "conflicted" if outcome == "conflicted" else "refused" if outcome == "refused" else "skipped", False
        # A REFUSED PUSH IS ABOUT THE BRANCH (finding a). Tried again when a head moves,
        # up to RESTACK_MAX_REFUSED refusals; then the worker's round and the ladder own it.
        if outcome == "refused" and int(prior.get("refusals") or 0) >= RESTACK_MAX_REFUSED:
            return True, (f"NOT DONE, not run again: the push was refused {prior.get('refusals')} times, last "
                          f"at {iso(prior.get('at') or now)} ({prior.get('why') or 'no reason printed'}); {nxt}"), "refused", False
        # Where the day rule is left, the part of #1373's reason the heads cannot answer:
        # main's tip could not be read (a moved head cannot be proved), or pr-restack.py
        # crashed ("a restack that crashes is not asked again every hour"). Same PR head
        # inside RESTACK_EVERY_S is not rerun, and the line says which of the two held it.
        if ((not tip or outcome == "crashed") and prior.get("head") == head
                and now - int(prior.get("at") or 0) < RESTACK_EVERY_S):
            why = "pr-restack.py crashed on this head" if outcome == "crashed" else \
                f"origin's {base} tip could not be read, so a moved head cannot be proved"
            return True, (f"not run: {why}; then a PR head is restacked once per {hours(RESTACK_EVERY_S)}, "
                          f"next from {iso(int(prior.get('at') or 0) + RESTACK_EVERY_S)}"), "skipped", False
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
            return False, f"pr-restack.py exited {rc} (log {log}): {summary}", "restack", False
        got = {k: int(m.group(1)) for k in ("restacked", "conflicted", "failed")
               for m in [re.search(rf"{k} (\d+)", summary)] if m}
        if got.get("restacked", 0) == 0 and got.get("failed", 0) > 0:
            # pr-restack.py returns 0 with "failed 1" when the remote rejects the push; that
            # was recorded "ran" and repeated a day later (wave 3 verifier, finding a).
            why = restack_refusal(log, n) or "pr-restack.py printed no reason"
            state["restacks"][key].update(outcome="refused", why=why, refusals=refusals + 1)
            save_state(state_path(), state)
            return True, (f"NOT DONE, recorded as failed: the push was refused ({why}; log {log}), refusal "
                          f"{refusals + 1} of {RESTACK_MAX_REFUSED}; {nxt}"), "refused", True
        if got.get("conflicted", 0) > 0 and got.get("restacked", 0) == 0:
            state["restacks"][key]["outcome"] = "conflicted"
            save_state(state_path(), state)
            return True, f"NOT DONE, conflicted (log {log}): {summary}; {nxt}", "conflicted", True
        state["restacks"][key]["outcome"] = "ran"
        save_state(state_path(), state)
        return True, f"pr-restack.py ran: {summary}", "", True
    if d["action"] == "merge":
        ok, what = merge(pr)
        write = "order-open" if what.startswith("not merged, its PRD OS order is open") else "merge"
        return ok, what, "" if ok else write, ok
    if d["action"] == "update":
        # A FAILED CALL IS NOT A FAILED REBASE (PR #693 round 1, major). The record
        # was written before the call, as a review's is, so a 502 read next hour as
        # "the head did not move" and sent an approved, green PR to the red close
        # table. Now the call's outcome is recorded after the call: a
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
                           f"the next run asks again until GitHub moves the head"), "update-branch", False
        return True, (f"update-branch asked; GitHub writes a new head, and pr-owner decides it again after "
                      f"{hours(QUIET_S)} of quiet (a new head needs its own review)"), "", True
    if d["action"] == "review":
        argv = ["bash", str(ROOT / "kipi"), "review", n, "--repo", pr["path"], "--post"]
        if d.get("full"):
            argv = ["env", "KIPI_REVIEW_LIGHT=0", *argv]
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
                           f"posted); not recorded as asked, so the next run asks again (log {log}){detail}"), "review", False
        if d.get("full") and 0 <= rc < 124:   # stopped by its time limit or a signal, it read nothing
            state["orders"][key]["full"] = head
            save_state(state_path(), state)
        if rc == REVIEW_REFUSED_RC:
            # A cap, reopen or size refusal is a decision, not a failed review.
            # The record names the next actor and is read back, so this PR is
            # not asked again at the same head and nothing is alerted.
            _ref = run([sys.executable, str(SCRIPTS / "review-rounds.py"), "refused",
                        "--dir", str(worker_state_dir() / "pr-reviews"),
                        "--slug", slug, "--pr", str(n), "--head", head], timeout=30)
            _line = (_ref[1] or "").strip() if _ref[0] == 0 else ""
            if _line:
                return True, f"the reviewer refused this head ({_line}) (log {log})", "", True
            return True, ("the reviewer refused this head; its refusal record could not be read, "
                          f"the log names the next step (log {log})"), "", True
        if rc == 0:
            return True, "review posted", "", True
        if rc >= 128 or rc < 0:
            sig = rc - 128 if rc >= 128 else -rc
            try:
                name = f" ({signal.Signals(sig).name})"
            except ValueError:
                name = ""
            detail = f": {tail}" if tail else ""
            return False, f"review process terminated by signal {sig}{name} (log {log}){detail}", "review-signal", False
        detail = f": {tail}" if tail else ""
        return False, f"review exited {rc} (log {log}){detail}", "review", False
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
            return False, f"close failed: {' '.join(err.split())[:160]}", "close", False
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
        return not write, what, write, not write
    return True, "nothing to do", "", False


# ---------------------------------------------------------------- main

WRITES = ("outside", "sync-red", "restack", "take-in", "seal", "merge", "update", "review", "close-superseded", "close-requeue", "close-comment")
STALL_HANDOFFS = ("outside-filed", "ladder")
RUNS = WRITES + STALL_HANDOFFS


def act(pr: dict, d: dict, state: dict, now: int) -> tuple[bool, str, str]:
    """Apply one decision, then report fresh work to stall-check.

    A handoff is not work: outside-filed and ladder write nothing. Each is
    recorded once per PR head, so the row ages out and stall-check can flag a
    handoff that never moves instead of being kept fresh by the hourly pass.
    """
    ok, what, write, fresh = _act(pr, d, state, now)
    key = f"{pr['slug']}#{pr['number']}"
    handoff = ""
    if ok and d["action"] in STALL_HANDOFFS:
        handoff = f"{d['action']}:{pr['head']}"
        if (state.get("stall_handoffs") or {}).get(key, {}).get("mark") == handoff:
            handoff = ""
    if ok and (handoff or (fresh and d["action"] in WRITES)):
        rc, out, err = record_stall_action(pr, d["action"])
        if rc != 0:
            detail = " ".join((err or out).split())[-160:]
            print(f"stall-check record failed for {pr['slug']}#{pr['number']}: {detail}",
                  file=sys.stderr)
        elif handoff:
            state.setdefault("stall_handoffs", {})[key] = {"at": now, "mark": handoff}
            save_state(state_path(), state)
    return ok, what, write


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

    hatch_open = False
    if args.apply:
        rc, out, err = run(["bash", str(SCRIPTS / "break-glass-main-protection.sh"), "close-overdue"])
        hatch_open = rc != 0   # the script tells it; this run ends with 2, whatever else it does
        if rc != 0 or out or err:
            print(f"break-glass close-overdue exited {rc}: {' '.join((out + ' ' + err).split())}")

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
            return 2 if hatch_open else 0
    state = load_state(spath)
    now = now_s()

    rows, targets = fleet_repos(ROOT)
    if not rows:
        print("REFUSED: fleet_candidates returned no repo at all, not even home", file=sys.stderr)
        return 3
    counts = {k: 0 for k in ("skip", "reopened", "outside-filed", "ladder", "young", "wait", "hold", "unowned") + WRITES
              + ("merge-order-open",) + tuple(f"restack-{w}" for w in RESTACK_APART)}
    n_repos = n_excluded = n_unreadable = n_prs = 0
    n_failed = int(hatch_open)
    review_left = 1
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
        slug = slug_for(ROOT, path, targets)
        if not slug:
            paused = pause_file(path)
            n_excluded += bool(paused)
            n_unreadable += not paused
            print(f"EXCLUDED {name}: {paused} is present (kill switch)" if paused
                  else f"UNREADABLE {name}: no GitHub slug for {path}")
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
        # ASK-3829; founder 2026-12-28: a stuck ticket is ready when its project starts.
        paused = pause_file(path, slug)
        try:
            raw = gh_json(["pr", "list", "-R", slug, "--state", "open", "--limit", str(LIST_LIMIT), "--json", PR_FIELDS])
        except (RuntimeError, ValueError) as exc:
            if paused:
                n_excluded += 1
                print(f"EXCLUDED {name} ({slug}): {paused} is present (kill switch); gh pr list failed: {exc}")
            else:
                n_unreadable += 1
                print(f"UNREADABLE {name} ({slug}): gh pr list failed: {exc}")
            continue
        if paused:
            n_excluded += 1
            print(f"EXCLUDED {name} ({slug}): {paused} is present (kill switch)")
        road_repo = Path(path, ".github/workflows/road.yml").exists()
        if road_repo:
            try:
                list_repairs(slug, raw or [], args.apply)
            except (RuntimeError, ValueError) as exc:
                n_unreadable += not paused   # a paused project is no failure; the next hour lists them
                print(f"UNREADABLE {name} ({slug}): could not list road repairs: {exc}")
        if paused:
            mine = [r for r in raw or [] if road_repo and not only_sync and owned_upkeep(r)]
            for item in sorted((r for r in raw or [] if r not in mine), key=lambda r: int(r["number"])):
                if not only_sync or (item.get("headRefName") or "").startswith(REGISTRY_OWNED):
                    print(f"ready {slug}#{item['number']} ({item.get('headRefName')}): waits for the project start: {paused} | "
                          + owner_next_text({"next": "the project starts, then pr-owner reads live ownership signals"}))
            raw = mine
        if road_repo and not paused:
            try:
                n_failed += owed_orders(slug, path, state, now, args.apply)
            except (RuntimeError, ValueError) as exc:
                n_unreadable += 1
                print(f"UNREADABLE {name} ({slug}): could not read owed road repairs: {exc}")
        if road_repo and ask_unread_road(slug, path, raw, state, now, args.apply):
            n_failed += 1
        if not paused and len(raw or []) < LIST_LIMIT:
            listed[slug] = {f"{slug}#{int(r['number'])}" for r in raw or []}
        for item in sorted(raw or [], key=lambda r: int(r["number"])):
            n_prs += 1
            pr = normalize(slug, name, path, item)
            tag = f"{slug}#{pr['number']} ({pr['branch']})"
            if only_sync and not pr["branch"].startswith(REGISTRY_OWNED):
                counts["unowned"] += 1
                print(f"unowned {tag}: {name} is not a dispatch repo; pr-owner owns only the "
                      f"fleet's {SYNC_PREFIX}* and {OWN_PREFIX}* PRs there | "
                      + owner_next_text({"owner": "UNKNOWN", "next": "the repo joins the dispatch set or a fleet-owned actor claims the PR"}))
                continue
            owned = session_branch(pr["branch"])
            rec = (state.get("orders") or {}).get(f"{slug}#{pr['number']}") or {}
            needs_detail = (now - (pr["created"] or now) >= AGE_S or is_sync_pr(pr)
                            or (road_repo and not owned) or (road_repo and rec.get("order")))
            if not needs_detail and pr["provenance"] == ci_redrive().SAME_REPO and not paused:
                try:
                    pr["ladder"] = ladder_check(pr)
                except (OSError, RuntimeError, ValueError) as exc:
                    counts["hold"] += 1; n_unreadable += 1
                    print(f"hold {tag}: could not read it ({exc}) | " + owner_next_text({"next": "repair the cap-ladder read; pr-owner retries next run"}))
                    continue
            if needs_detail:
                try:
                    if pr["provenance"] == ci_redrive().SAME_REPO:
                        detail = gh_json(["pr", "view", str(pr["number"]), "-R", slug, "--json", DETAIL_FIELDS])
                        pr = normalize(slug, name, path, {**item, **(detail or {})})
                        st = gh_json(["api", f"repos/{slug}/commits/{pr['head']}/status"])
                        pr["reviewer"] = reviewer_state((st or {}).get("statuses"), floor)
                        if pr["touches_ledger"]:
                            pr["lessons"] = lessons_verdict(slug, pr)
                        if pr["ci"] == "none":
                            if (slug, pr["base"]) not in no_ci_at:
                                no_ci_at[(slug, pr["base"])] = no_workflows(slug, pr["base"])
                            pr["no_ci"] = no_ci_at[(slug, pr["base"])]
                        pr["ladder"] = "" if paused else ladder_check(pr)   # the ladder skips a paused project, so its PR would wait for nobody
                    else:
                        # A fork's commits and nothing else: the 12h quiet gate needs
                        # its last push (round 3, minor). No status, no Linear.
                        detail = gh_json(["pr", "view", str(pr["number"]), "-R", slug, "--json", "commits"])
                        pr = normalize(slug, name, path, {**item, **(detail or {})})
                except (RuntimeError, ValueError) as exc:
                    counts["hold"] += 1
                    n_unreadable += 1
                    print(f"hold {tag}: could not read it ({exc}) | "
                          + owner_next_text({"next": "repair the PR read; pr-owner retries next run"}))
                    continue
            # The judge is asked last, for it costs GitHub calls, and not again at a head this file ended with. After a close
            # that leaves the PR blocked it is: a branch can carry a second open order (PR 2005 round 2).
            more = rec.get("sealed") and rec.get("head") == pr["head"] and pr["merge_state"] == "BLOCKED"
            if (road_repo and pr["provenance"] == ci_redrive().SAME_REPO and not pr["draft"] and not pr.get("ladder")
                    and pr["ci"] != "red" and pr["mergeable"] == "MERGEABLE" and (more or rec.get("head") != pr["head"])
                    and not pr["branch"].startswith((SYNC_PREFIX, LESSONS_PREFIX))
                    and (more or now - (pr["pushed"] or now) >= (QUIET_S if owned else BROWSER_QUIET_S)
                         and (not owned or now - (pr["created"] or now) >= AGE_S))):
                rc, out, err = run([sys.executable, str(SPEC_GATE), "--road", str(pr["number"])], cwd=path)
                if rc not in (0, 2):   # no answer is not "it has one" (PR 1891 round 1)
                    n_unreadable += 1
                    print(f"hold {tag}: the road judge gave no answer ({' '.join((out or err).split())[-160:]}) | "
                          + owner_next_text({"next": "repair the road-judge read; pr-owner retries next run"}))
                    continue
                pr["no_order"] = "no order of its own" in out
                opened = OPEN_ORDER.search(out)
                pr["open_order"] = opened.group(1) if opened else ""
                pr["judge_no"] = " ".join(out.split())[:400] if rc == 2 and not opened and not pr["no_order"] else ""
            # BASE TIP IS READ LIVE, LIKE act() RECORDS IT (PR #1531 round 3, major). gh's
            # baseRefOid is a snapshot on the PR record, not the base branch's live
            # tip, so comparing it with state["restacks"][key]["main"] (written by
            # act() from remote_tip) made the lessons terminal check False on every
            # run. A finished restack at this head is the one case that reaches that check,
            # at a cost of one ls-remote per such PR per run.
            prior = (state.get("restacks") or {}).get(f"{slug}#{pr['number']}") or {}
            if prior.get("outcome") in RESTACK_FINISHED and prior.get("head") == pr.get("head"):
                pr["base_now"] = remote_tip(pr["path"], pr["base"] or "main")
            d = decide(pr, now, state, read_ticket, review_left, set(args.skip))
            counts[d["action"]] += 1
            if d["action"] == "hold":
                # A HOLD IS AN UNREAD PR (PR #659 round 5, minor). With Linear down
                # every red PR holds, and exit 0 told launchd-health-check.py the
                # run owned them. Same exit 2 as a GitHub read that failed.
                n_unreadable += 1
            if d["action"] == "review" or (d["action"] == "take-in" and not d.get("comment")):
                review_left -= 1
            if d["action"] not in RUNS:
                print(f"{d['action']} {tag}: {d['reason']} | {owner_next_text(d)}")
                continue
            if mode == "dry":
                print(f"[dry] would {d['action']} {tag}: {d['reason']} | {owner_next_text(d)}")
                continue
            ok, what, write = act(pr, d, state, now)
            if d.get("held"):
                # decide() saw a write of ours that did not take; asking again can land, but this run did not prove it.
                ok, what, write = False, f"held, not closed (the reason says why); {what}", write or d.get("held_write") or "held"
            recount(counts, d["action"], ok, write)
            if write == "take-in" and not d.get("comment"):
                review_left += 1   # no review ran, so the next PR gets it, every hour (PR 1891 round 1)
            if not ok:
                n_failed += 1
                if d["action"] not in ("outside", "sync-red"):  # an alert failing is its own retry, at act()
                    what += "; " + held_alert(pr, d, what, write, state, now)
                if write == "order-open":
                    rec = (state.get("held") or {}).get(f"{pr['slug']}#{pr['number']}") or {}
                    if rec.get("head") == pr["head"] and "merge/order-open" in (rec.get("filed") or {}):
                        counts["merge"] -= 1
                        counts["merge-order-open"] += 1
                        n_failed -= 1
            print(f"{d['action'].upper()} {tag}: {d['reason']} -> {what} | {owner_next_text(d)}")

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
          f"{n_prs} open PR(s): {summary}; {n_failed} failed")
    return 2 if (n_unreadable or n_failed) else 0


if __name__ == "__main__":
    sys.exit(main())
