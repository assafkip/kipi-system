#!/usr/bin/env python3
"""cap-ladder.py: the one consumer of every cap in the fleet (ASK-3824).

WHY THIS FILE EXISTS
--------------------
Every cap in the loop ended in a page and a parked state that nothing read:

    converge.sh       3 rounds, record-capout, "Parked -- until you clear it"
    pr-review-agent   3 review rounds, PENDING status, "needs a human decision"
    linear-worker.sh  3 attempts, "Human action needed", skipped every tick
    linear-worker.sh  2 rebase rounds, conflict_paged, "needs a human"
    linear-dor-drafter 3 redrafts, terminal marker, needs-scope stays on
    review-redrive    one machine attempt per head, then a page, then nothing

Both redrives skip a capout, the worker skips a ticket at 3 attempts, and
wip_release then only fired at 5 open sana/ PRs in one repo (gone since 2026-12-23). Measured 2026-11-08: no
target repo had more than 3, so every capped PR sat open with no mover
(dead-end audit, ~/.config/kipi/handoffs/2026-11-08-dead-end-audit.md).

THE FOUNDER'S RULINGS, the spec for the ladder below:
  2026-11-06 "after 3 failed merges we must stop, change agent and use fable to
             do a full rca"
  2026-11-08 "So you're telling me if Fable does the root cause and Opus still
             fails? After that it just hangs and goes nowhere."
  2026-11-08 "What's the point of timed retries? What's gonna change in seven,
             fourteen or 28 days?"
  2026-11-08 "but what happens if nothing changed? the ticket just stays?"
  iteration-speed.md rule 2: the same failure twice means stop and diagnose.

THE LADDER (one rung per cap event, per issue, counter kept)
------------------------------------------------------------
  rung 1  rca       a fresh model (Fable, fable-escalate.py --kind rca) writes an
                    RCA of the full packet, then the work continues.
  rung 2  runner    a new RCA, and the next attempt runs on Codex (ledger flag
                    ladder_runner_codex, read by linear-worker.sh).
  rung 3  rescope   a new RCA, needs-scope, and linear-dor-drafter.py --issue
                    rewrites the Definition of Ready in the same run.
  rung 4  finish    Opus with tools works the PR's own branch: it lands the PR or
                    cuts it to the part that is ready. Nothing is split.
  rung 5+ decide    NO TIMED RETRY. One recorded decision. The scheduled run takes
                    it once finish ran on this PR, or was asked for 3 times and never
                    ran. A head no reviewer with tools has read is read or spared
                    first. A hand run (--issue) also needs --rung decide:
                      CLOSE       Canceled with the RCA path and an EVIDENCE line.
                      BLOCKED-ON  an open owned ticket, an open fleet PR, or
                                  FOUNDER-DECISION (spend, access, outside reach).
                    Two unusable answers leave the PR open and red.

  A BLOCKED-ON ticket is held (ledger flag ladder_hold, read by the worker) and
  re-enters ONLY on an event since its decision: (a) its blocker closed, (b) a
  file its last attempt touched or its RCA names changed on origin/main, (c) its
  description changed, (d) the worker's model config changed. No event, no run,
  and one log line naming the event it waits on. A ticket that is the blocker of
  N held tickets is picked first in its priority band (cap-ladder-blockers.json).

So nothing just stays: every capped ticket either moves on a rung, ends on a
recorded decision, or waits on a named, owned event, and the report file lists
each one with what it waits on. Two rows are marked red there, and each has a
consumer: a capped ticket with no decision on file keeps its cap, so this script
asks again at its next run (every 2h); a blocker that lost its owner:* label gets
owner:sana back from linear-owner-sweep.py (com.kipi.linear-owner-sweep, 02:00),
before this script's next 2-hourly run reads it again.

HOW "CONTINUE" IS MADE REAL, ON THE SAME PR
-------------------------------------------
A review-capped PR gets no more reviews at its old head (its round count is
review records on disk, which nothing may delete). Rungs 1 to 3 keep that PR and
raise its round budget by one for the next commit. Rung 4 gives the ticket back
on the PR's own branch, so the worker lands the PR or cuts it to the ready part.
A fresh pick of a ticket with no open PR still cuts its tree from origin/main
with `worktree add -B`, so the ladder opens a PR from the stored branch only
when there is no open one left to continue.

SINGLE WRITERS. The ladder's own state, report and blockers files are written
only here, through a temp file and a rename under a lock. The attempts ledger is
written only through attempts-ledger.py. GitHub only through gh. Each outside
call is a seam the test drives.

Exit is always 0 under launchd; the summary line says what happened.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import functools
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path.home()
# ASK-458: a registry row's board name has ONE derivation,
# linear_registry.linear_project; a retyped copy agrees the day it is written
# and then drifts (ASK-729, ASK-840). Loaded by explicit path beside this file,
# at import, so a missing module fails loudly here and never inside a guarded
# call (PR #1040 r1), and no sys.path entry can pick up another copy.
def _load_linear_registry():
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("linear_registry", HERE / "linear_registry.py")
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    return _mod


linear_registry = _load_linear_registry()


def _load_cap_states(name: str = "cap_states"):
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location(name, HERE / f"{name}.py")
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    return _mod


cap_states = _load_cap_states()
enter = cap_states.enter
may_close = cap_states.may_close
finish_ran_record = cap_states.finish_ran
record_finish_run = cap_states.record_finish


MAX_ATTEMPTS = cap_states.MAX_ATTEMPTS
FLEET_MIN_TICKETS = 3                 # rung 0: distinct tickets on one refusing check
FLEET_WINDOW_HOURS = 24
DECISION_AGAIN_HOURS = 20      # no PR, no head that can move: rested()
RUNG_NAMES = {1: "rca", 2: "runner", 3: "rescope", 4: "finish"}
CLOSE_RUNG = max(RUNG_NAMES) + 1      # decide: the first rung that can close a PR. Never write the number
FINISH_TRIES = 3                      # finishes asked for on one branch with no run record, then decide
RUNNER_FLAG = "ladder_runner_codex"   # read by linear-worker.sh ladder_runner_for
# Reviews (including dispute judges) started in this run. main() reads the delta
# around step 3, so a review that never reaches the reviewer takes no slot.
JOB = "cap-ladder.py (com.kipi.cap-ladder, every 2h)"
LANE_PREFIX = "sana/"
SYNC_PREFIX = "kipi-sync/"
UNREAD_REPOS = set()                  # not listed by gh, or left out by a guard that gave no answer
SPENT_ISSUES = set()                  # redrafts spent and no open PR: clear_caps gives one more draft (ASK-3829)


def env_path(name: str, default: Path) -> Path:
    return Path(os.environ.get(name) or default)


def finish_runs_path() -> Path:
    return Path(os.environ.get("CAP_LADDER_FINISH_RUNS") or (STATE.parent / "finish-runs.jsonl"))


STATE = env_path("CAP_LADDER_STATE", HOME / ".local/state/kipi/cap-ladder/state.json")
FINISH_RUNS = env_path("CAP_LADDER_FINISH_RUNS", STATE.parent / "finish-runs.jsonl")
RUNS = env_path("CAP_LADDER_RUNS", FINISH_RUNS.parent / "runs.jsonl")
ATTEMPTS = env_path("CAP_LADDER_ATTEMPTS", HOME / ".config/kipi/linear-worker-attempts.json")
REVIEWS = env_path("CAP_LADDER_REVIEWS", HOME / ".config/kipi/pr-reviews")
REGISTRY = env_path("CAP_LADDER_REGISTRY", HERE.parent.parent.parent / "instance-registry.json")
# review-risk-lib.sh risk_kick_second_seat's one-start-per-sha stamps (ASK-7787).
SEAT_STAMPS = env_path("CAP_LADDER_SEAT_STAMPS", HOME / ".local/state/kipi/risk-second-seat")
WORKER_LOG = env_path("CAP_LADDER_WORKER_LOG",
                      env_path("KIPI_STATE_DIR", HOME / ".config/kipi") / "linear-worker.log")
LEDGER = [sys.executable, str(HERE / "attempts-ledger.py")]


def cmd(name: str, default: list) -> list:
    """A seam: the env var holds a command line, else the real one."""
    raw = os.environ.get(name)
    return shlex.split(raw) if raw else default


GH = cmd("CAP_LADDER_GH", ["gh"])
SYNC = cmd("CAP_LADDER_SYNC", [sys.executable, str(HERE / "linear-sync.py")])
FABLE = cmd("CAP_LADDER_FABLE", [sys.executable, str(HERE / "fable-escalate.py")])
DRAFTER = cmd("CAP_LADDER_DRAFTER", [sys.executable, str(HERE / "linear-dor-drafter.py")])
REVIEWER = cmd("CAP_LADDER_REVIEWER", ["bash", str(HERE / "pr-review-agent.sh")])
REVIEW_DISPUTE = cmd("CAP_LADDER_REVIEW_DISPUTE", [sys.executable, str(HERE / "review_dispute.py")])
# THE ONE ARMER (ASK-6802). automerge_arm in pr-verdict-lib.sh is what converge.sh,
# linear-worker.sh and rearm-degraded-approvals.sh call; it runs spec-merge-gate.py
# first (ASK-4947), so an inline `gh pr merge --auto` here would skip that gate.
# Prints "<state>|<new>|<err>". Args: <pr> <checkout dir> <errlog> <slug> <approved head>.
# THE CHECKOUT MUST BE THE PR (PR #1087 round 1, minor 4): automerge_arm resolves
# the repo from its cwd, so a checkout whose gh resolves elsewhere would arm the
# wrong PR. Read the PR from that cwd first, as pr-owner.py and
# rearm-degraded-approvals.sh do, and arm only on the same url and head.
ARM_SCRIPT = r'''
lib="$0"; pr="$1"; dir="$2"; log="$3"; slug="$4"; head="$5"
seen="$(cd "$dir" && gh pr view "$pr" --json url,headRefOid -q '.url+" "+.headRefOid' 2>>"$log")" || {
  printf 'unknown|0|the pre-arm read from %s failed\n' "$dir"; exit 0; }
case "$seen" in
  */"$slug"/pull/"$pr"" $head") ;;
  *) printf 'unknown|0|%s reads PR #%s as %s, not %s at %s\n' "$dir" "$pr" "$seen" "$slug" "${head:0:8}"; exit 0 ;;
esac
source "$lib" && automerge_arm "$pr" "$dir" "$log"
printf '%s|%s|%s\n' "$AUTOMERGE_ARM_STATE" "$AUTOMERGE_ARM_NEW" "$AUTOMERGE_ARM_ERR"
'''
ARMER = cmd("CAP_LADDER_ARM", ["bash", "-c", ARM_SCRIPT, str(HERE / "pr-verdict-lib.sh")])
SPEC_GATE = cmd("CAP_LADDER_SPEC_GATE", [sys.executable, str(HERE / "spec-merge-gate.py")])
PS = cmd("CAP_LADDER_PS", ["ps", "-Ao", "pid=,args="])

# Every path this script writes, every outside writer it calls, and the live
# lanes dir it reads (KIPI_LANES_DIR, PR #732 round 1 minor: a test that missed
# it read the founder's real markers). Under pytest main() refuses unless ALL
# are redirected (PR #687 review, minor 4).
LIVE_VARS = ("CAP_LADDER_STATE", "CAP_LADDER_STATUS", "CAP_LADDER_REPORT", "CAP_LADDER_BLOCKERS",
              "CAP_LADDER_ATTEMPTS", "CAP_LADDER_FINISH_RUNS", "CAP_LADDER_RUNS",
              "CAP_LADDER_LINEAR_LOG", "CAP_LADDER_GH", "CAP_LADDER_SYNC",
              "CAP_LADDER_FABLE", "CAP_LADDER_DRAFTER", "KIPI_LANES_DIR", "KIPI_FOUNDER_NOTIFY_CMD", "CAP_LADDER_ALERT",
              "CAP_LADDER_ARM", "CAP_LADDER_WORKER_LOG", "CAP_LADDER_ALERT_TO_LINEAR")


def now() -> datetime:
    fixed = os.environ.get("CAP_LADDER_NOW")
    return datetime.fromisoformat(fixed) if fixed else datetime.now(timezone.utc)


def run(argv: list, timeout: int = 120) -> tuple[int, str]:
    """(rc, stdout). On a failure the stderr rides along, so a caller can tell
    gh's 404 from a network fault."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        out = (p.stdout or "").strip()
        return p.returncode, out if p.returncode == 0 else (out + "\n" + (p.stderr or "")).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return 99, str(exc)


def say(msg: str) -> None:
    print(f"{now().strftime('%Y-%m-%dT%H:%M:%SZ')} cap-ladder: {msg}", flush=True)


REFUSING_CHECK_RE = re.compile(r"🥊\s*([A-Za-z0-9_.-]+):")
COMMIT_REFUSAL_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) WARN: "
    r"(?P<issue>[A-Z][A-Z0-9]*-\d+): the commit of the runner's edits was refused\b")
# The log the worker says it wrote, inside the WARN: "(...see <path>)".
SEE_LOG_RE = re.compile(r"\bsee (/[^\s;)]+)\)")
# A pytest failure line under a refusal: "FAILED tests/test_x.py::test_y" or "ERROR ...".
FAILED_TEST_RE = re.compile(r"\b(?:FAILED|ERROR) ([\w./-]+\.py)(?:::|\s|$)")
# The banner that opens one lefthook pre-commit run: "│ 🥊 lefthook v2.1.6  hook: pre-commit │".
LEFTHOOK_RUN_RE = re.compile(r"lefthook v[\d.]+\s+hook: pre-commit")


def _same_log(said: str, path: Path) -> bool:
    try:
        return Path(said).resolve() == Path(path).resolve()
    except OSError:
        return False


def worker_refusal_scan(path: Path, at: datetime | None = None) -> tuple[dict, dict, dict | None]:
    """({issue: latest check}, {issue: refusal count}, {issue: failing test files}) in 24h.

    A commit refusal's WARN names only the ticket. The check that refused it is
    the nearest lefthook failure summary above it; a repeated WARN line for the
    same commit reuses that check instead of consuming the next one. The failing
    test files are the FAILED/ERROR lines since the previous WARN.
    """
    at = at or now()
    cutoff = at - timedelta(hours=FLEET_WINDOW_HOURS)
    try:
        # One line in memory at a time (ASK-7562): read whole, a 191 MB log took 1.9 GB.
        lines = (l for raw in open(path, errors="replace") for l in raw.splitlines())
    except OSError:
        return {}, {}, None    # None: unread, so no fleet hold is released on it
    latest: dict = {}
    counts: dict = {}
    tests: dict = {}
    seen: dict = {}
    pending = ""
    block_tests: set = set()
    for line in lines:
        check = REFUSING_CHECK_RE.search(line)
        if check:
            pending = check.group(1)
            continue
        # A REFUSAL'S TESTS ARE ITS OWN RUN'S (ASK-7814). Collected back to the previous WARN,
        # ASK-7784's 10:37Z refusal named 9 test files, 8 from its runner's own earlier
        # output, and test_launchd.py put ASK-7567, ASK-7741 and ASK-7784 in one false group.
        if LEFTHOOK_RUN_RE.search(line):
            block_tests = set()
            continue
        m = COMMIT_REFUSAL_RE.match(line)
        if not m:
            hit = FAILED_TEST_RE.search(line)
            if hit:
                block_tests.add(hit.group(1).rsplit("/", 1)[-1])
            continue
        # A WARN THAT NAMES ANOTHER LOG IS A TEST'S, NOT THIS WORKER'S (ASK-7774).
        # A worker test suite wrote "ASK-9 ... (see /var/folders/.../worker.log)"
        # into the real log, and ASK-9 was counted as the third verify ticket.
        said = SEE_LOG_RE.search(line)
        if said and not _same_log(said.group(1), path):
            pending, block_tests = "", set()
            continue
        ts = datetime.strptime(m.group("ts"), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        key = (m.group("ts"), m.group("issue"))
        if key in seen:
            check_name, failed = seen[key]
            first = False
        else:
            check_name, failed = pending, frozenset(block_tests)
            seen[key] = (check_name, failed)
            pending, block_tests = "", set()
            first = True
        if not check_name or ts < cutoff or ts > at + timedelta(minutes=5):
            continue
        issue = m.group("issue")
        if first:
            counts[issue] = counts.get(issue, 0) + 1
        if issue not in latest or ts >= latest[issue][0]:
            latest[issue] = (ts, check_name)
            tests[issue] = failed
    return {issue: check for issue, (_, check) in latest.items()}, counts, tests


def worker_refusal_causes(path: Path, at: datetime | None = None) -> dict:
    """{issue: refusing check} from each ticket's latest refusal in 24h."""
    return worker_refusal_scan(path, at)[0]


def fleet_refusal_groups(causes: dict, minimum: int = FLEET_MIN_TICKETS,
                         tests: dict | None = None) -> dict:
    """{check: [issues]} for checks that refused this many distinct tickets.

    A ticket whose refusal names failing tests counts toward its check only when
    one of those test files failed on `minimum` tickets. ASK-7774: the 24h verify
    and pytest groups were 3 and 5 tickets each failing its OWN test
    (test_subagent_report_recover.py, test_no_whatsapp.py, test_chief_updates.py
    ...), read as one shared fault, and each was held on a fleet ticket no script
    builds. A refusal with no test names (linear-identity) is the check itself,
    and counts as before.
    """
    tests = tests or {}
    per_test: dict = {}
    for issue, check in (causes or {}).items():
        for name in tests.get(issue) or ():
            per_test.setdefault((check, name), set()).add(issue)
    by_check: dict = {}
    for issue, check in (causes or {}).items():
        named = tests.get(issue) or ()
        if named and not any(len(per_test[(check, n)]) >= minimum for n in named):
            continue
        by_check.setdefault(check, set()).add(issue)
    return {check: sorted(issues) for check, issues in by_check.items()
            if len(issues) >= minimum}


def fleet_alert_message(check: str, issues: list) -> str:
    return (f"cap-ladder: the {check} pre-commit check refused commits on "
            f"{len(issues)} tickets in 24h; fix the shared check, not the tickets")


# THE SINK'S OWN REPLY SHAPES: alert-to-linear.py _TICKET_LINE, with its
# "alert-to-linear: " prefix. Copied, not imported: that module is 1,900 lines
# with its own imports, and every ladder copy a test writes would have to carry
# them. test_cap_ladder_hold_exits.py pins this copy against ticket_named().
# ASK-7774: this read only "filed|repeat", so after PR #1364 a digested alert was
# "filed no ticket" and ASK-7200 was held with no rung, every run.
FLEET_REPLY_RE = re.compile(
    r"^(?:alert-to-linear: )?(filed|repeat #\d+ on|digested into) ([A-Z][A-Z0-9]*-\d+)\b", re.M)


def file_fleet_ticket(check: str, issues: list, apply: bool) -> tuple[str, str, bool]:
    """(ticket, line, digested). One alert-to-linear ticket per refusing check.

    A digest reply names the shared intake digest (ASK-7162 today), not a
    ticket of this check's own: it is returned as digested with no ticket, so no hold is ever
    set on it (the digest never closes, so that hold would never end).
    """
    msg = fleet_alert_message(check, issues)
    if not apply:
        return "", f"[dry] would file one fleet ticket for the {check} refusal", False
    rc, out = run(ALERT_TO_LINEAR + [msg], timeout=180)
    m = FLEET_REPLY_RE.search(out)
    if rc == 0 and m and m.group(1) == "digested into":
        return "", (f"fleet refusal {check}: digested into {m.group(2)}, not a ticket of its own; "
                    f"{', '.join(issues)} climb their own rungs, never held on the digest"), True
    if rc == 0 and m:
        return m.group(2), f"fleet refusal {check}: one ticket {m.group(2)} for {', '.join(issues)}", False
    return "", f"fleet refusal {check}: alert-to-linear filed no ticket (rc {rc}); {out[-200:]}", False


# --- state: one writer, temp + rename under a lock ---------------------------

def read_state() -> dict:
    try:
        data = json.loads(STATE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(data: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
    os.replace(tmp, STATE)


# --- targets and their open PRs ----------------------------------------------

def slug_of(remote: str) -> str:
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?/?$", remote or "")
    return m.group(1) if m else ""


def _reviewed_slugs():
    """Review records prove coverage is needed even without a dispatch row."""
    reviewed = set()
    for directory in (REVIEWS, REVIEWS / "codex"):
        for path in directory.glob("*__pr-*.*"):
            match = re.match(r"^([^_]+)_(.+)__pr-\d+\..*", path.name)
            if match and path.is_file():
                reviewed.add(f"{match.group(1)}/{match.group(2)}")
    return reviewed


def targets(left_out: list | None = None) -> list:
    """List dispatch rows first, then every repository with a review record.

    Include a reviewed repository when its dispatch row is off or missing. Until
    2026-12-28 only dispatch rows were listed, so a change refused at the review
    cap in any other repository had no mover. The founder said "in every repo".
    The archived engagement stays out through pr-owner.py's archive guard, and a
    guard that cannot answer is not an allow.
    """
    raw = os.environ.get("CAP_LADDER_TARGETS")
    if raw:
        return json.loads(raw)
    out, seen = [], set()
    rows = []
    try:
        reg = json.loads(REGISTRY.read_text())
        sk = reg.get("skeleton") or {}
        out.append({"slug": slug_of(sk.get("remote", "")), "project": linear_registry.linear_project(sk),
                    "path": str(HERE.parent.parent.parent)})
        rows += reg.get("instances") or []
    except (OSError, ValueError):
        pass
    home = out[:1]
    try:
        rows += json.loads((HOME / ".config/kipi/dispatch-targets.json").read_text()).get("instances") or []
    except (OSError, ValueError):
        pass
    for r in rows:
        d = r.get("dispatch") or {}
        if d.get("enabled") is True:
            out.append({"slug": slug_of(d.get("expected_remote", "")),
                        "project": linear_registry.linear_project(r), "path": r.get("path", "")})
    final = []
    for t in out:
        if t["slug"] and t["slug"] not in seen:
            seen.add(t["slug"])
            final.append(t)

    reviewed = _reviewed_slugs()
    by_slug = {}
    for row in rows:
        slug = slug_of((row.get("dispatch") or {}).get("expected_remote", ""))
        if not slug and row.get("path") and reviewed - seen - set(by_slug):
            rc, remote = run(["git", "-C", row["path"], "remote", "get-url", "origin"])
            slug = slug_of(remote) if rc == 0 else ""
        by_slug[slug] = row
    for slug in sorted(reviewed - seen):
        row = by_slug.get(slug) or {}
        path = row.get("path", "") if Path(row.get("path") or "/nonexistent").is_dir() else ""
        final.append({"slug": slug, "project": linear_registry.linear_project(row) if row else "",
                      "path": path, "reviewed_only": True})

    guarded = []
    for target in final:
        try:
            denied = target not in home and _pr_owner().archived(target.get("path", ""), target["slug"])
            reason = "RULE-2026-10-23-B"
        except RuntimeError as exc:
            denied, reason = True, str(exc)
            UNREAD_REPOS.add(target["slug"])     # no answer is not a clean answer
        if not denied:
            guarded.append(target)
        elif left_out is not None:
            left_out.append(f"{target['slug']}: archive guard left it out: {reason}")
    return guarded


def open_prs(slug: str) -> list:
    rc, out = run(GH + ["pr", "list", "-R", slug, "--state", "open", "--limit", "200", "--json",
                        "number,headRefName,headRefOid,title,baseRefName,url,mergeable,isDraft,statusCheckRollup,autoMergeRequest,body"])
    if rc != 0:
        if "Could not resolve to a Repository" in out:
            say(f"{slug} has review records, but GitHub knows no such repository: deleted or renamed, nothing to climb")
            return []
        UNREAD_REPOS.add(slug)
        say(f"WARN gh could not list open PRs in {slug}; its caps wait for the next run")
        return []
    try:
        return json.loads(out or "[]")
    except ValueError:
        UNREAD_REPOS.add(slug)
        return []


def issue_of_branch(branch: str) -> str:
    # Any case (PR #913 round 1, finding 4): 16 branches here are sana/ASK-N-...
    m = re.match(r"^sana/(ask-\d+)(?:-.*)?$", branch or "", re.I)
    return m.group(1).upper() if m else ""


def issue_of_pr(branch: str, title: str = "") -> str:
    """The ticket a PR works: its sana/ask-N branch, else the one ASK id in its title.

    THE TITLE IS THE FALLBACK (ASK-5788). PR #885 sat on sana/fleet-plan-weekly-45
    with ASK-5782 in its title; the reviewer capped it and nothing took the cap,
    because only the branch was read. A lane branch still maps from the branch.
    """
    # A skeleton copy is no ticket's work, even when its title names one.
    if (branch or "").startswith(SYNC_PREFIX):
        return ""
    issue = issue_of_branch(branch)
    if issue:
        return issue
    # ONE id only (PR #913 round 1, finding 3): "revert the ASK-456 fix for
    # ASK-123" names two tickets, and guessing one closes the wrong PR.
    ids = {n for n in re.findall(r"\bASK-(\d+)\b", title or "", re.I)}
    return f"ASK-{ids.pop()}" if len(ids) == 1 else ""


def coverage_lines(tgts, listed) -> list:
    """Explain coverage gaps because reviewed-only repositories have no dispatcher."""
    extra = [target for target in tgts if target.get("reviewed_only")]
    slugs = ", ".join(target["slug"] for target in extra)
    lines = [f"{len(tgts)} repositories covered; reviewed, no dispatch row: {slugs}"] if extra else []
    with_prs = {slug for slug, _pr in listed}
    for target in (row for row in extra if row["slug"] in with_prs):
        slug = target["slug"]
        if not target.get("path"):
            lines.append(
                f"{slug}: no local path; no review can start there until instance-registry.json "
                "or ~/.config/kipi/dispatch-targets.json gives it one")
        if not target.get("project"):
            lines.append(f"{slug}: no Linear project; a cap on a ticket with no open PR cannot be mapped to it")
    for slug, pr in listed:
        branch = pr.get("headRefName") or ""
        number = pr["number"]
        if (issue_of_pr(branch, pr.get("title", ""))
                or not review_sigs(slug, number, REVIEWS, pr.get("headRefOid"), branch=branch)):
            continue
        if branch.startswith(SYNC_PREFIX):
            line = (
                f"{slug}#{number}: a skeleton copy has no root cause and no rung; pr-owner.py "
                "(com.kipi.pr-owner) moves it and the next kipi-update.sh run rebuilds it")
            lines.append(line)
        else:
            lines.append(f"{slug}#{number}: this branch names no ticket, so no rung can run on it")
    return lines


def is_lane_branch(branch: str, issue: str) -> bool:
    """True when `branch` is sana/<issue> or sana/<issue>-<suffix>, any case.

    ASK-6341: PR #762 sat capped on sana/ask-6337-hiring-signal. Rung 1 compared
    to sana/ask-6337 EXACTLY, deferred the suffix to pr-owner.py, and pr-owner
    skips PRs under 48h, so nobody moved it. The "-" keeps ask-12 and ask-1x
    from counting as ask-1. Rungs 1-3 and ladder_owns() both read it, so the
    ladder and pr-owner.py never disagree on who owns a capped lane PR.
    """
    lane, b = f"{LANE_PREFIX}{issue.lower()}", (branch or "").lower()
    return b == lane or b.startswith(lane + "-")


def title_mapped(pr: dict | None) -> bool:
    """True for a PR whose ticket came from its title, not its branch."""
    return bool(pr) and not issue_of_branch(pr.get("headRefName", ""))


# --- the cap events -----------------------------------------------------------

def read_ledger() -> dict:
    try:
        data = json.loads(ATTEMPTS.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


PR_CAP_KINDS = ("reviewcap:", "approvedmoved:", "escalated:")
REVIEW_MAX_ROUNDS = cap_states.review_rounds_max()
APPROVES = ("APPROVE", "APPROVE WITH NITS")


def review_cap_rounds() -> int:
    # A constant since ASK-6627: the reviewer no longer reads KIPI_REVIEW_MAX_ROUNDS (an agent
    # set it to 4 to finish PR #1210), so a ladder that still read it would disagree with
    # the reviewer about when a PR is capped.
    return REVIEW_MAX_ROUNDS


def _rounds_mod():
    import importlib.util
    spec = importlib.util.spec_from_file_location("review_rounds_ladder", str(HERE / "review-rounds.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@functools.lru_cache(maxsize=1)
def _pr_owner():
    """pr-owner.py, the one reader of the pause file and of the archive guard."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("pr_owner_ladder", str(HERE / "pr-owner.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@functools.lru_cache(maxsize=1)
def _drafter():
    import importlib.util
    spec = importlib.util.spec_from_file_location("dor_drafter_ladder", str(HERE / "linear-dor-drafter.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def raise_one_round(slug: str, pr_number) -> None:
    """The ladder's ONE channel past the review cap (ASK-6627): a one-shot raise token.

    Replaces `env KIPI_REVIEW_MAX_ROUNDS=n`, which any agent shell could also set. Writes the
    raise file the reviewer reads and the same row in this ladder's raises.jsonl, which the
    reviewer requires to agree. It names no round: the reviewer grants one round beyond its OWN
    count, so the two can never disagree about the number (PR #1225 round 1).
    """
    _rounds_mod().write_raise(str(REVIEWS), slug, str(pr_number), now().isoformat(),
                              str(STATE.parent / "raises.jsonl"))


def review_record(reviews: Path, slug: str, pr_number) -> dict:
    """The gate engine's verdict record for one PR (pr-review-agent.sh writes it), or {}."""
    p = reviews / f"{slug.replace('/', '_')}__pr-{pr_number}.verdict.json"
    try:
        d = json.loads(p.read_text())
        return d if isinstance(d, dict) and d.get("usable") is True else {}
    except (OSError, ValueError):
        return {}


def review_record_fault(reviews: Path, slug: str, pr_number) -> bool:
    """True when the verdict file exists but is not a JSON object."""
    p = reviews / f"{slug.replace('/', '_')}__pr-{pr_number}.verdict.json"
    try:
        d = json.loads(p.read_text())
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    return not isinstance(d, dict)


def review_refusal(reviews: Path, slug: str, pr: dict | None) -> dict | None:
    """The reviewer's refusal record at this PR's live head, or None.

    review-rounds.py read_refusal is the one reader: a newer verdict or a newer
    ladder raise retires the record there, so it does here too.
    """
    head = str((pr or {}).get("headRefOid") or "")
    if not head:
        return None
    for directory in (Path(reviews), Path(reviews) / "codex"):
        found = _rounds_mod().read_refusal(str(directory), slug, str(pr.get("number")), head)
        if found:
            return found
    return None


def _review_file_key(slug: str) -> str:
    # repo-slug-lib.sh artifact_key: slash is a path separator in the shell writer,
    # so the filename has '_' there, and anything outside the safe set is '_'.
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(slug).replace("/", "_"))


def _review_files_in(directory: Path, slug: str, pr_number) -> list:
    """(path, has_findings) for this PR's review files in one engine dir."""
    found = []
    if not directory.is_dir():
        return found
    for path in sorted(directory.glob(f"{_review_file_key(slug)}__pr-{pr_number}-*.md")):
        try:
            text = path.read_text(errors="replace")
        except OSError:
            text = ""
        found.append((path, bool(re.search(r"^FINDINGS:\s*$(.*?)^END FINDINGS\s*$",
                                           text, re.M | re.S))))
    return found


def _review_files(reviews: Path, slug: str, pr_number) -> list:
    """(path, has_findings) for this PR's review files in both record dirs."""
    found = []
    for d in (reviews, reviews / "codex"):
        found += _review_files_in(d, slug, pr_number)
    return found


def _row_for_work(row: dict, slug: str, pr_number, branch: str, issue: str) -> bool:
    if row.get("slug") != slug or str(row.get("pr")) != str(pr_number):
        return False
    if not branch and not issue:
        return True
    return bool(branch and row.get("branch") == branch) or bool(issue and row.get("issue") == issue)


def counted_rounds(slug: str, pr_number, reviews: Path, branch: str = "", issue: str = ""):
    """Counted rounds for this PR's work, or None when the records cannot tell.

    The reviewer counts only its own engine folder, so this reads each engine
    folder separately and takes the larger count, never the sum. A PR with one
    round in each folder has one round, not two (finding-11). No review file
    and no ledger row for this work means None: a lost record must not take the
    cap away.

    An upper bound: with no head and no base branch it also counts a merged PR's rounds,
    which the reviewer leaves out (#1607). It is asked only when the reviewer itself left a
    cap marker or a last round, so the surplus can keep that cap and never make one.
    """
    reviews = Path(reviews)
    try:
        rr = _rounds_mod()
        counts = []
        for directory in (reviews, reviews / "codex"):
            found = [path for path, has_findings in _review_files_in(directory, slug, pr_number)
                     if has_findings]
            a = 0
            for path in found:
                if rr.round_counts(str(directory), slug, str(path)):
                    a += 1
            if not branch and not issue:
                if found:
                    counts.append(a)
                continue
            rows = rr._rows(str(directory))
            any_row = any(_row_for_work(r, slug, pr_number, branch, issue) for r in rows)
            if not found and not any_row:
                continue
            counts.append(max(a, rr.count(str(directory), slug, issue or "", branch or "")))
        return max(counts) if counts else None
    except Exception:
        return None


def _disproved(slug: str, rec: dict) -> bool:
    """True when every blocker and major of this record's review was proved false by a dispute."""
    review = str(rec.get("review") or "")
    if not review:
        return False
    d = str(REVIEWS / "codex" if Path(review).parent.name == "codex" else REVIEWS)
    try:
        rr = _rounds_mod()
        return bool(rr._blocking_lines(d, review)) and not rr.open_blocking(d, slug, review)
    except Exception:
        return False


def _approved_waits():
    import importlib.util
    spec = importlib.util.spec_from_file_location("approved_waits_ladder", str(HERE / "approved_waits.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def running_ci_checks(rollup) -> list:
    """Names of non-reviewer checks still running, using approved_waits' slot rule and RUNNING."""
    aw = _approved_waits()
    out = []
    for c in rollup or []:
        name = c.get("name") or c.get("context") or ""
        if aw.is_not_ci(name, c.get("workflowName")):
            continue
        if c.get("__typename") == "CheckRun" or "conclusion" in c:
            if (c.get("status") or "COMPLETED") != "COMPLETED":
                out.append(name)
        elif (c.get("state") or "").upper() in aw.RUNNING:
            out.append(name)
    return out


def waits_on_github(slug: str, pr: dict | None) -> str:
    """"PR #N waits on GitHub: ..." for a PR approved at its CURRENT head, or "" (ASK-3866).

    The scar: kipi-system #1304, approved on its head with auto-merge armed at 19:13Z
    on 2026-12-21, was closed 12 minutes later while CI ran, and its ticket rebuilt
    twice. Every close in this file (decide CLOSE, BLOCKED-ON, a closed ticket's
    PR) is reached from main() after this check, so one check covers them.
    """
    if not pr:
        return ""
    aw = _approved_waits()
    line = aw.waits_on(review_record(REVIEWS, slug, pr["number"]), pr.get("headRefOid") or "",
                       pr.get("mergeable") or "UNKNOWN", aw.ci_word(pr.get("statusCheckRollup")),
                       draft=bool(pr.get("isDraft")), rollup=pr.get("statusCheckRollup") or [],
                       auto_merge=pr.get("autoMergeRequest"))
    return f"PR #{pr['number']} {aw.kept_word(line)}: {line}" if line else ""


def order_open(slug: str, pr: dict, tgts: list) -> bool:
    """B8 of the hard cases: the worker named the ladder, the ladder named GitHub, and both waited.
    The worker's road_close closes the order, never this script."""
    if pr.get("autoMergeRequest"):
        return False
    aw = _approved_waits()
    rollup = pr.get("statusCheckRollup")
    if aw.ci_word(rollup) != "green" or aw.risk_held(rollup):
        return False
    path = next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")
    if not path:
        return False
    number, head = pr["number"], pr["headRefOid"]
    rc, out = run(SPEC_GATE + [str(number), "--dir", path])
    return (rc == 2 and f"REFUSED PR #{number} at {head[:8]}:" in out
            and "reads status:" in out)


def review_sigs(slug: str, pr_number, reviews: Path, head: str | None,
                branch: str = "", issue: str = "") -> list:
    """The review-cap signatures of one open PR.

    A FINISHED LAST ROUND IS A CAP (ASK-5788). The marker is written only when
    a 4th review is refused, so a PR whose round 3 ended REQUEST CHANGES waited
    for someone to ask again (#909 had its refusal triggered by hand). The
    reviewer's own record carries its round number, so this reads its count, it
    does not keep a second one.
    APPROVED, THEN A NEW HEAD, IS NOT RUNG 1 (ASK-5788, PR #892): round 3
    approved, CI went red, the one-line fix had no route but an override of the
    cap. That PR gets `approvedmoved`, which climb() answers with one delta
    review. An approval of the CURRENT head is no cap at all.
    `head` None (pr-owner.py's call) keeps the marker-only answer.
    """
    rec = review_record(reviews, slug, pr_number)
    marked = any((d / f".round-cap-{slug.replace('/', '_')}-pr-{pr_number}").exists()
                 for d in (reviews, reviews / "codex"))
    # usable_round, never round: round counts blips too (PR #913 round 1, finding 1).
    # A record from before usable_round existed does not count as a last round;
    # that PR still reaches the ladder through the refusal marker and its kick
    # (round 2, minor 3: falling back to `round` would bring finding 1 back).
    last_round = isinstance(rec.get("usable_round"), int) and rec["usable_round"] >= review_cap_rounds()
    # COUNTED ROUNDS ONLY: a marker or a usable_round left by a round that a dispute
    # gave back is not a cap.
    if marked or last_round:
        counted = counted_rounds(slug, pr_number, reviews, branch, issue)
        if counted is not None and counted < review_cap_rounds():
            marked = False
            last_round = False
    approved = rec.get("verdict") in APPROVES
    if head is not None and rec.get("head_sha") == head and _no_read_left(rec, head, slug, pr_number):
        return [f"reviewcap:{slug}#{pr_number}"]
    if head is not None and approved and (marked or last_round):
        if _approved_waits().approved_at(rec, head):
            return []
        return [f"approvedmoved:{slug}#{pr_number}@{head}"]
    if marked or (last_round and not approved):
        return [f"reviewcap:{slug}#{pr_number}"]
    return []


def cap_sigs(e: dict, slug: str = "", pr_number=None, reviews: Path = REVIEWS, head: str | None = None,
             branch: str = "", issue: str = "") -> list:
    """Every cap signature one ledger entry holds, for one open PR or none.

    THE ONE DEFINITION OF "CAPPED". find_caps (this file) and ladder_owns (read
    by pr-owner.py, ASK-3962) both ask it, so the two consumers can never
    disagree about which PRs the ladder owns. Two copies of one rule is how a
    PR ends up with two writers, or with none.
    """
    out = []
    e = e if isinstance(e, dict) else {}
    if e.get("capout"):
        out.append(f"capout:{e.get('capout_at', '')}")
    if isinstance(e.get("count"), int) and e["count"] >= MAX_ATTEMPTS:
        out.append(f"attempts:{e.get('last', '')}")
    if e.get("conflict_paged"):
        out.append(f"conflict:{e.get('last_conflict', '')}")
    if pr_number is not None:
        for key in e:
            m = re.match(r"^review_escalated_[a-z]+_pr(\d+)_", key)
            if m and m.group(1) == str(pr_number):
                out.append(f"escalated:{key}")
        # Both engines: pr-review-agent.sh writes the codex engine's marker one
        # directory down (ENGINE_DIR=$OUT_DIR/codex).
        out += review_sigs(slug, pr_number, reviews, head, branch=branch, issue=issue)
        if head and review_refusal(reviews, slug, {"number": pr_number, "headRefOid": head}):
            out.append(f"refusal:{slug}#{pr_number}")
    return out


def find_caps(ledger: dict, prs_by_issue: dict, slug_by_pr: dict) -> dict:
    """{issue: [signature, ...]} for every cap that holds a ticket or PR now.

    A signature names ONE cap event. The ladder clears what it consumed, so a
    signature still present on the next run is either new or a write that
    failed, and both deserve the next look. Only an OPEN PR carries the PR-keyed
    caps (escalation, review cap): a closed one is history.
    """
    caps: dict = {}
    for issue in set(ledger) | set(prs_by_issue):
        pr = prs_by_issue.get(issue)
        sigs = cap_sigs(ledger.get(issue) or {}, slug_by_pr.get((issue, pr["number"]), "") if pr else "",
                        pr["number"] if pr else None, head=pr.get("headRefOid", "") if pr else None,
                        branch=pr.get("headRefName", "") if pr else "", issue=issue)
        if sigs:
            caps[issue] = sigs
    return caps


def ladder_owns(slug: str, number: int, branch: str, state_dir: str, title: str = "",
                head: str | None = None) -> str:
    """"" when cap-ladder.py does not own this PR, else a one-line reason.

    For pr-owner.py (ASK-3962), which loads this file by path and yields any PR
    the ladder owns. A lane branch is sana/<id> or sana/<id>-<suffix>
    (is_lane_branch): rungs 1-3 act on both, so this answer covers both, or
    pr-owner.py would close-requeue the same capped PR (PR #982 round 1, major 1).
    Any other branch with an ASK id is not the ladder's. A branch with no ASK id is the ladder's when its
    title names exactly one (issue_of_pr, ASK-5788) AND the PR holds a cap of
    its own (review cap, escalation); a ticket capout never claims it.
    `state_dir` is the worker's
    KIPI_STATE_DIR, where the attempts ledger and pr-reviews/ live.
    """
    issue = issue_of_pr(branch, title)
    if not issue or (issue_of_branch(branch) and not is_lane_branch(branch, issue)):
        return ""
    try:
        e = (json.loads((Path(state_dir) / "linear-worker-attempts.json").read_text()) or {}).get(issue) or {}
    except (OSError, ValueError):
        e = {}
    if not issue_of_branch(branch):
        # A title-mapped PR is the ladder's only on a cap of ITS OWN (review cap,
        # escalation): a worker capout belongs to the worker's sana/ask-N PR,
        # never to a PR that mentions the id (PR #913 round 1, finding 3).
        e = {k: v for k, v in e.items() if k.startswith("review_escalated_")}
    sigs = cap_sigs(e, slug, number, Path(state_dir) / "pr-reviews", head=head,
                    branch=branch, issue=issue)
    if e.get(HOLD_FLAG):
        sigs.append("held on a BLOCKED-ON decision")
    if not sigs:
        return ""
    return f"cap-ladder owns it: {issue} holds {', '.join(s.split(':', 1)[0] for s in sigs)}"


HOLD_FLAG = "ladder_hold"             # read by linear-worker.sh, issue loop
BLOCKERS = env_path("CAP_LADDER_BLOCKERS", HOME / ".config/kipi/cap-ladder-blockers.json")
REPORT = env_path("CAP_LADDER_REPORT", HOME / ".local/state/kipi/cap-ladder/report.json")
STATUS = env_path("CAP_LADDER_STATUS", HOME / ".local/state/kipi/morning-status.jsonl")
OPEN_TYPES = ("backlog", "unstarted", "started", "triage")
DEAD_TYPES = ("completed", "canceled", "duplicate")
ASK_CHARS = 1000                      # the one bound on a stored ask (status_add)


# --- THE MORNING STATUS FILE: this script is its one writer ------------------
# Founder rulings: spend, access and outside reach are "parked with its reason
# and listed in the morning status file. It is not a page." The file is the
# RECORD. Two readers: founder_asks.py renders the unresolved entries as a
# section of /q-morning, and notify_new_asks() below hands every unsent entry to
# chief's phone gate. The brief alone reached nobody: it runs when the founder
# types it (schedule retired 2026-09-11) and he does not type it ("I dont use the
# q-morning - I use chief", founder 2026-11-12). Each line carries the one command
# that releases the hold: `cap-ladder.py --resolve <ask id>`.
# Other jobs add asks through `cap-ladder.py --founder-ask`, never by appending.

def _status_rows() -> list:
    try:
        return [json.loads(l) for l in STATUS.read_text().splitlines() if l.strip()]
    except (OSError, ValueError):
        return []


def _status_write(rows: list) -> None:
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATUS.with_suffix(f".tmp.{os.getpid()}")
    tmp.write_text("".join(json.dumps(r) + "\n" for r in rows))
    os.replace(tmp, STATUS)


def _status_locked(fn):
    lock = STATUS.with_suffix(".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        return fn()


def status_add(issue: str, kind: str, ask: str, rca: str = "", source: str = JOB) -> str:
    """Append one unresolved ask and return its id; the same ask, still open, returns ITS id.

    EACH ASK HAS ITS OWN ID, and a hold names the id it waits on (PR #662 review
    round 2, major). Keyed on the issue alone, a resolved ask stayed on disk and
    released every LATER founder hold on that issue: a ticket re-entered on a
    decision nobody made. Dedupe is on the ask text too, so a second distinct
    ask on one issue is listed, not dropped (round 2, minor).

    A DEDUPE RETURNS THE OPEN ROW'S ID, NEVER "" (round 3, major). It returned
    "", the hold stored that as its ask_id, and ask_resolved("") is False by
    construction: a ticket re-capped on the same ask stayed held after the
    founder ran the printed --resolve, which reported success.

    CLIPPED, NEVER REFUSED (PR #687 review, major 1). The stored ask is the first
    ASK_CHARS characters, flagged `clipped` so founder_asks.py marks it and names
    the RCA that holds the rest. The dedupe compares the clipped text, the same
    form that is stored, so a re-cap on one long ask finds its open row.
    """
    stored = ask[:ASK_CHARS]

    def go():
        rows = _status_rows()
        same = [r for r in rows if r.get("issue") == issue and r.get("kind") == kind
                and r.get("ask") == stored and not r.get("resolved") and r.get("id")]
        if same:
            return same[-1]["id"]
        ask_id = f"{issue}:{hashlib.sha256((kind + ask + now().isoformat()).encode()).hexdigest()[:10]}"
        row = {"id": ask_id, "at": now().isoformat(), "issue": issue, "kind": kind, "ask": stored,
               "source": source, "rca": rca, "resolved": False,
               "resolve": f"python3 q-system/.q-system/scripts/cap-ladder.py --resolve {ask_id}"}
        if len(ask) > ASK_CHARS:
            row["clipped"] = True
        rows.append(row)
        _status_write(rows)
        return ask_id
    return _status_locked(go)


# Env vars an agent runner sets in the shells it starts. Claude Code sets
# CLAUDECODE in every tool shell, `claude -p` worker runs included; Codex sets
# CODEX_SANDBOX in its sandboxed shells.
AGENT_ENV = ("CLAUDECODE", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED")

# THE CONTEXT A RESOLVE MUST SHOW TO COUNT AS THE FOUNDER'S ANSWER (Sana's
# decision, PR #668 round 3, finding 2). A terminal on stdin and no agent marker.
# A --resolve from an agent shell (CLAUDECODE set, no tty) un-parked a ticket
# under a permanent comment saying the founder answered; --by is free text, so
# it cannot decide. Refusing a real answer costs one morning line asked again;
# accepting a false one is a comment Linear cannot delete. So it fails closed.
# launchd is not a key: a job has no terminal, and a GUI app's terminal carries
# XPC_SERVICE_NAME, so that field cannot tell a person from a job.
# capability_block_expiry.answered() reads this line (one line, a literal: it is
# parsed, not imported). ask_resolved() below does not use it yet: ASK-4221.
FOUNDER_RESOLVE_CTX = {"tty": True, "agent_env": []}


def resolve_ctx() -> dict:
    """The process context a resolve ran in, recorded beside its --by name.

    EVIDENCE, NOT PROOF (PR #687 review, minor 5). The channel's premise is that
    only the founder decides, and a resolve recorded no actor, so an agent that ran
    the printed command looked like the founder afterwards. --by is free text any
    caller can type, so the row also keeps what the process can see of itself: a
    terminal on stdin, the agent markers in its env, the launchd label. An agent
    that scrubs its own env can still hide; the record makes that a choice, not
    the default."""
    try:
        tty = os.isatty(sys.stdin.fileno())
    except (OSError, ValueError, AttributeError):
        tty = False
    return {"tty": tty, "agent_env": [v for v in AGENT_ENV if os.environ.get(v)],
            "launchd": os.environ.get("XPC_SERVICE_NAME", "") if os.environ.get("XPC_SERVICE_NAME") != "0" else "",
            "user": os.environ.get("USER", "")}


def status_resolve(ref: str, note: str = "", by: str = "") -> int:
    """Resolve ONE ask: by its id, or, given an issue, its newest unresolved ask
    (round 2, minor: resolving every ask on the issue stamped one note on all).

    NEWEST IS THE LAST ROW IN THE FILE, not the largest `at`. Rows are appended
    under the lock, so file order is write order; two asks written in the same
    second tied on `at`, and max() then resolved the OLDER one (ASK-4069, found
    by the lifecycle test with a fixed clock)."""
    ctx = resolve_ctx()

    def go():
        rows = _status_rows()
        open_rows = [r for r in rows if not r.get("resolved") and (r.get("id") == ref or r.get("issue") == ref)]
        if not open_rows:
            return 0
        target = next((r for r in open_rows if r.get("id") == ref), None) or open_rows[-1]
        target.update(resolved=True, resolved_at=now().isoformat(), note=note[:300],
                      resolved_by=(by or "unnamed")[:80], resolved_ctx=ctx)
        _status_write(rows)
        return 1
    return _status_locked(go)


SEND_LOCK_WAIT_S = int(os.environ.get("CAP_LADDER_SEND_WAIT_S") or 90)   # env: the test's second-sender case
NOTIFY_KIND = "The list of your open decisions"   # chief's fallback line reads "<kind> is in the app Chat"
ALERT = cmd("CAP_LADDER_ALERT", ["bash", str(HERE / "slack-notify.sh")])   # engineering signal -> Sana's triage
ALERT_TO_LINEAR = cmd("CAP_LADDER_ALERT_TO_LINEAR", [sys.executable, str(HERE / "alert-to-linear.py")])
_NOTIFY_MOD = None


def _notify_mod():
    global _NOTIFY_MOD
    if _NOTIFY_MOD is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("kipi_founder_notify_ladder", str(HERE / "founder_notify.py"))
        _NOTIFY_MOD = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_NOTIFY_MOD)
    return _NOTIFY_MOD


def founder_ask_message(n: int) -> str:
    """The phone line. It names no ticket, path or command, so chief's gate passes it
    as is (test_founder_message_census.py runs this exact text through the real gate).
    The asks themselves travel as `detail`, which chief saves to his app Chat; sending
    them as the line got the whole text refused ('engineering-on-whatsapp', PR #778
    review round 1, major) and left him a bare fallback link."""
    return f"{n} decision{'' if n == 1 else 's'} waiting for you."


def founder_ask_detail(rows: list) -> str:
    lines = []
    for r in rows:
        lines.append(f"{r.get('issue')}: {r.get('ask')}" + (" [clipped]" if r.get("clipped") else ""))
        lines.append(f"When done: {r.get('resolve')}")
    return "\n".join(lines)


def _send_lock(wait_s: int):
    """The open lock file of THE sender, or None if another sender held it for wait_s.

    A lock of its own, not the status lock: the status lock is held to read and to
    stamp only, so a recorder (--founder-ask) never waits behind a send to chief."""
    lock = STATUS.with_suffix(".send.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock, "w")
    deadline = time.monotonic() + wait_s
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except OSError:
            if time.monotonic() >= deadline:
                fh.close()
                return None
            time.sleep(0.2)


def notify_new_asks(apply: bool = True, alert: bool = False, timeout: int = 60) -> str:
    """THE ONE SENDER: hand every unresolved, unsent ask to chief's phone gate as ONE message.

    WHY (founder 2026-11-12, "nothing should be waiting for me"): the status file's
    one reader was /q-morning, which he does not open, so every ask in it reached
    nobody. The full list with the command that releases each ask goes to his app
    Chat as `detail`.

    SPLIT FROM THE RECORDER (PR #778, RCA rca-founder-ask-send-three-rounds-2026-11-12.md).
    --founder-ask used to send inline. Three review rounds each found a new hole in
    that send: a lock held across the call to chief, a cap that bounded the call and
    not the lock wait, an ask stamped sent with no detail saved, N pings per sweep.
    Now --founder-ask only records and returns. This function is the only caller of
    chief for asks: the scheduled run (every 2h) and `--send-asks`, which the two
    --founder-ask callers start once after their sweep.

    THE STATUS LOCK IS HELD TO READ AND TO STAMP, NEVER ACROSS deliver(). Senders
    queue on a send lock of their own, so a hung chief delays the next send and
    nothing else: a recorder and a --resolve never wait on it.

    SENT IS WHAT CHIEF SAID. `notified_at` is stamped only when deliver() reports
    delivered AND detail_saved is True: delivered with the detail lost left him a
    count and no decisions. Any other outcome leaves every ask unsent for the next
    send. A stamp lands only on the asks that were in the batch; an ask recorded
    during the send waits for the next one. Returns a line for the run log.

    `alert` (scheduled run only): a failed send is filed to Sana through the fleet alert
    path, one line per failed run, so an ask is never unsent with nobody told."""
    def read_unsent():
        return [r for r in _status_rows() if not r.get("resolved") and not r.get("notified_at") and r.get("id")]
    if not apply:
        # A DRY RUN TAKES NO LOCK (ASK-7814): every status write is an atomic os.replace,
        # so a plain read is never torn, and a dry run creates no lock file.
        todo = read_unsent()
        return f"[dry] founder asks: would send {len(todo)} unsent to chief's phone gate" if todo else "founder asks: none unsent"
    gate = _send_lock(SEND_LOCK_WAIT_S)
    if gate is None:
        return "founder asks: another send is still running; this one leaves the unsent asks to it or the next run"
    try:
        todo = _status_locked(read_unsent)
        if not todo:
            return "founder asks: none unsent"
        try:
            verdict = _notify_mod().deliver(founder_ask_message(len(todo)), detail=founder_ask_detail(todo),
                                            kind=NOTIFY_KIND, timeout=timeout)
        except Exception as exc:   # a broken notifier must leave the asks retryable, never stamped
            verdict = {"delivered": False, "reason": f"notify raised {type(exc).__name__}: {str(exc)[:120]}"}
        if verdict.get("delivered") and verdict.get("detail_saved") is not True:
            verdict = {"delivered": False, "reason": "chief delivered the line but did not save the detail"}
        if not verdict.get("delivered"):
            why = f"founder asks: {len(todo)} unsent, chief did not deliver ({str(verdict.get('reason') or 'no reason')[:120]}); retried next send"
            if alert:
                try:
                    subprocess.run([*ALERT, "cap-ladder: " + why], capture_output=True, text=True, timeout=30)
                except (OSError, subprocess.SubprocessError):
                    pass
            return why
        stamp = now().isoformat()
        ids = {r["id"] for r in todo}

        def mark():
            rows = _status_rows()
            for r in rows:
                if r.get("id") in ids and not r.get("notified_at"):
                    r["notified_at"] = stamp
            _status_write(rows)
        _status_locked(mark)
        return f"founder asks: {len(todo)} sent to chief"
    finally:
        gate.close()


def ask_resolved(ask_id: str) -> bool:
    return bool(ask_id) and any(r.get("id") == ask_id and r.get("resolved") for r in _status_rows())


def sweep_dead_asks(apply: bool) -> int:
    """Every OPEN ask whose ticket is closed in Linear is resolved as moot. Returns how many.

    ONE PLACE OWNS AN ASK'S END, keyed on the asks themselves (PR #687 rounds 1 to
    3, RCA q-system/output/rca/rca-founder-ask-outlives-ticket-three-rounds-2026-11-09.md).
    Each round tied the ask's end to a ladder code path, and each round found a
    path that dropped it: the two state.pop sites (round 1), a release by event
    (b), (c) or (d) (round 2), and a SPLIT or CLOSE that replaced the decision row
    and its ask_id (round 3). The ticket is the truth, so the ticket is read. This
    also ends asks the ladder never made (--founder-ask callers). An unreadable
    ticket is read again at the next run; a dry run only says what it would do."""
    open_by_issue: dict = {}
    for r in _status_rows():
        if not r.get("resolved") and r.get("id") and r.get("issue"):
            open_by_issue.setdefault(r["issue"], []).append(r["id"])
    done = 0
    for issue, ids in sorted(open_by_issue.items()):
        t = ticket(issue)
        st = (t or {}).get("state_type")
        if st not in DEAD_TYPES:
            continue
        for ask_id in ids:
            if not apply:
                say(f"[dry] {issue}: is {st}; would resolve its founder ask {ask_id} as moot")
                done += 1
            elif status_resolve(ask_id, f"moot: {issue} is {st} in Linear", by=JOB):
                say(f"{issue}: is {st}; its founder ask {ask_id} is resolved as moot")
                done += 1
    return done


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
    os.replace(tmp, path)


# --- Linear: reads, and the three writes a decision needs ---------------------

_SYNC_MOD = None


def _sync():
    global _SYNC_MOD
    if _SYNC_MOD is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("kipi_linear_sync_ladder", str(HERE / "linear-sync.py"))
        _SYNC_MOD = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_SYNC_MOD)
    return _SYNC_MOD


def ticket(issue: str) -> dict | None:
    """{state_type, labels, project, title, desc_hash, ...} or None when unreadable."""
    fixture = os.environ.get("CAP_LADDER_LINEAR_FIXTURE")
    try:
        if fixture:
            i = (json.loads(Path(fixture).read_text()) or {}).get(issue)
            if i is None:
                return None
            return dict(i, desc_hash=hashlib.sha256((i.get("description") or "").encode()).hexdigest()[:16],
                        text=f"{i.get('title') or ''}\n\n{i.get('description') or ''}")
        data = _sync().graphql(
            "query($id:String!){issue(id:$id){id title description state{type} team{id} "
            "project{id name} labels{nodes{name}} relations{nodes{type relatedIssue{identifier}}} "
            "inverseRelations{nodes{type issue{identifier}}}}}", {"id": issue})
        i = data.get("issue") or {}
        return {"state_type": (i.get("state") or {}).get("type", ""),
                "labels": [n["name"] for n in (i.get("labels") or {}).get("nodes") or []],
                "project": (i.get("project") or {}).get("name") or "", "title": i.get("title") or "",
                "description": i.get("description") or "",
                "desc_hash": hashlib.sha256((i.get("description") or "").encode()).hexdigest()[:16],
                "text": f"{i.get('title') or ''}\n\n{i.get('description') or ''}",
                "uuid": i.get("id"), "team_id": (i.get("team") or {}).get("id"),
                "project_id": (i.get("project") or {}).get("id"),
                "relations": i.get("relations") or {},
                "inverseRelations": i.get("inverseRelations") or {}}
    except Exception as exc:  # noqa: BLE001 - one unreadable ticket must not stop the run
        say(f"WARN could not read {issue} from Linear ({str(exc)[:120]}); it waits for the next run")
        return None


def founder_release(issue: str) -> str:
    # 2026-12-28: quoted founder words let a hand run work this one paused ticket.
    try:
        path = Path(os.environ.get("KIPI_FOCUS_GATE") or Path.home() / ".config/kipi/focus-gate/focus.json")
        data = json.loads(path.read_text())
        only = data.get("only") if isinstance(data, dict) else None
        released = only.get("released") if isinstance(only, dict) else None
        text = released.get(issue) if isinstance(released, dict) else None
        quoted = re.search(r'"([^"]+)"', text) if isinstance(text, str) else None
        return text if quoted and quoted.group(1).strip() else ""
    except (OSError, ValueError, TypeError, RuntimeError):
        return ""


def step0_labelled(label: str = "") -> list | None:
    """Open tickets carrying label, as {id, text, description}; None when unread."""
    label = label or STEP0_LABEL
    fixture = os.environ.get("CAP_LADDER_LINEAR_FIXTURE")
    try:
        if fixture:
            rows = (json.loads(Path(fixture).read_text()) or {}).items()
            return [{"id": k, "description": v.get("description") or "", "text": f"{v.get('title') or ''}\n\n{v.get('description') or ''}"}
                    for k, v in rows if label in (v.get("labels") or [])
                    and v.get("state_type") in OPEN_TYPES]
        out, cur = [], None
        while True:
            d = _sync().graphql(
                "query($l:String!,$c:String){issues(first:100,after:$c,filter:{labels:{name:{eq:$l}},"
                "state:{type:{nin:[\"completed\",\"canceled\"]}}}){nodes{identifier title description}"
                " pageInfo{hasNextPage endCursor}}}", {"l": label, "c": cur})["issues"]
            out += [{"id": n["identifier"], "description": n.get("description") or "", "text": f"{n.get('title') or ''}\n\n{n.get('description') or ''}"}
                    for n in d["nodes"]]
            if not d["pageInfo"]["hasNextPage"]:
                return out
            cur = d["pageInfo"]["endCursor"]
    except Exception as exc:  # noqa: BLE001 - the sweep must not stop the ladder
        say(f"WARN could not read the {label} tickets ({str(exc)[:120]}); next run retries")
        return None


def spent_tickets() -> dict:
    """{issue: signature} of the tickets the drafter gave up on. Nobody took them (ASK-3829). The text is in
    the signature: a new spent draft is a new cap, a clear that did not land is the old one."""
    return {r["id"]: "redraftcap:" + hashlib.sha256(r["description"].encode()).hexdigest()[:16]
            for r in step0_labelled("needs-scope") or [] if _drafter().redraft_state(r["description"])[1]}


def owned_open(t: dict | None) -> bool:
    return bool(t) and t.get("state_type") in OPEN_TYPES and any(
        l.startswith("owner:") for l in t.get("labels") or [])


def lin(op: str, **kw):
    """state / relate / describe -> True. Seam: CAP_LADDER_LINEAR_LOG. No create path."""
    log = os.environ.get("CAP_LADDER_LINEAR_LOG")
    if log:
        # CAP_LADDER_LINEAR_FAIL=state: Linear answers success:false (test seam).
        if op in os.environ.get("CAP_LADDER_LINEAR_FAIL", "").split(","):
            return False
        with open(log, "a") as fh:
            fh.write(json.dumps(dict(op=op, **kw)) + "\n")
        return True
    g = _sync().graphql
    if op == "state":
        t = ticket(kw["issue"]) or {}
        states = g('query($t:ID!){workflowStates(filter:{team:{id:{eq:$t}}}){nodes{id type}}}',
                   {"t": t.get("team_id")})["workflowStates"]["nodes"]
        sid = next((s["id"] for s in states if s["type"] == kw["type"]), None)
        res = g("mutation($id:String!,$i:IssueUpdateInput!){issueUpdate(id:$id,input:$i){success}}",
                {"id": kw["issue"], "i": {"stateId": sid}})
        return bool((res.get("issueUpdate") or {}).get("success"))
    if op == "relate":
        a, b = ticket(kw["blocker"]) or {}, ticket(kw["blocked"]) or {}
        res = g("mutation($i:IssueRelationCreateInput!){issueRelationCreate(input:$i){success}}",
                {"i": {"issueId": a.get("uuid"), "relatedIssueId": b.get("uuid"), "type": "blocks"}})
        return bool((res.get("issueRelationCreate") or {}).get("success"))
    if op == "describe":
        res = g("mutation($id:String!,$i:IssueUpdateInput!){issueUpdate(id:$id,input:$i){success}}",
                {"id": kw["issue"], "i": {"description": kw["text"]}})
        return bool((res.get("issueUpdate") or {}).get("success"))
    raise ValueError(op)


def own_chain() -> set:
    """The PIDs of this process and every ancestor."""
    chain, pid = set(), os.getpid()
    for _ in range(16):
        chain.add(pid)
        rc, line = run(["ps", "-o", "ppid=", "-p", str(pid)], timeout=5)
        ppid = line.strip()
        if rc != 0 or not ppid.isdigit() or int(ppid) <= 1:
            break
        pid = int(ppid)
    return chain


def _not_mine(row: str, chain: set) -> bool:
    """A row with a leading PID in my chain is me; a row with no PID (the
    suite's ps fixture prints bare argv) is never me."""
    head = row.strip().split(None, 1)
    return not (head and head[0].isdigit() and int(head[0]) in chain)


SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
# ps on this Mac shows a running Python as ".../Python.app/Contents/MacOS/Python", 69 of 74
# rows on 2026-12-24. A list of lower-case names called every one of them "not a run".
PYTHONS = re.compile(r"(python|pypy)[0-9.]*", re.I)
WRITER_SCRIPTS = {"cap-ladder.py", "linear-worker.sh", "converge.sh", "pr-review-agent.sh"}


def _program_argv(argv: list) -> int | None:
    """Index of the script this process actually runs, or None.

    A shell with -c quotes another command; its text is not a run. grep, echo
    and a read-only script name passed as an argument are not runs either.
    """
    if not argv:
        return None
    i = 0
    while i < len(argv) and os.path.basename(argv[i]) == "env":
        i += 1
        while i < len(argv) and (argv[i].startswith("-") or "=" in argv[i]):
            i += 1
    if i >= len(argv):
        return None
    base = os.path.basename(argv[i])
    if base in SHELLS:
        rest = argv[i + 1:]
        if any(a.startswith("-") and not a.startswith("--") and "c" in a[1:] for a in rest):
            return None
        j = i + 1
        while j < len(argv) and argv[j].startswith("-"):
            j += 1
        return j if j < len(argv) else None
    if PYTHONS.fullmatch(base):
        j = i + 1
        while j < len(argv):
            if argv[j] == "-m":
                return j + 1 if j + 1 < len(argv) else None
            if argv[j].startswith("-"):
                j += 1
                continue
            return j
        return None
    if base in WRITER_SCRIPTS:
        return i
    if base == "kipi" and i + 1 < len(argv) and argv[i + 1] == "review":
        return i
    return None


def live(issue: str, pr: dict | None) -> bool:
    rc, table = run(PS, timeout=20)
    if rc != 0:
        return True   # cannot see the table: assume live, the cost is one night
    # MY OWN CALL CHAIN IS NOT A SECOND WRITER (PR #899 round 1, finding 1).
    # `cap-ladder.py --issue ASK-n`, and a worker run as `--issue ASK-n`,
    # matched "--issue ASK-n" below, so the worker's same-tick call was held
    # by itself on every tick. Filtered by PID, not argv (PR #903 round 1,
    # Codex P1): an argv filter also hid a second writer started identically.
    chain = own_chain()
    rows = [l for l in table.splitlines() if _not_mine(l, chain)]
    # ONLY WRITERS COUNT (PR #903 round 1, Codex P1): a bare "--issue ASK-n"
    # also matched a read-only `ticket_step0.py --issue ASK-n` and the
    # drafter, so a concurrent check held the same-tick cancel.
    # pr-owner.py starts the reviewer as `bash kipi review <n> ... --issue ASK-n`
    # (PR #903 round 4, minor 2): a writer too, and it was missing here.
    for row in rows:
        try:
            argv = shlex.split(row)
        except ValueError:
            argv = row.split()   # ps prints no quotes: one apostrophe must not hide a writer
        if argv and argv[0].isdigit():
            argv = argv[1:]
        at = _program_argv(argv)
        if at is None:
            continue
        program = os.path.basename(argv[at])
        if program not in WRITER_SCRIPTS and program != "kipi":
            continue
        if issue in argv[at + 1:] or f"--issue={issue}" in argv[at + 1:]:
            return True
        # A REVIEWER NAMES ITS PR, AND OFTEN NO TICKET: pr-owner.py and lessons-daily.sh
        # pass the number alone, right after the script (PR #1508 round 7).
        first = at + (2 if program == "kipi" else 1)
        if pr and program in ("kipi", "pr-review-agent.sh") and argv[first:first + 1] == [str(pr["number"])]:
            return True
    return False


def lane_hold(issue: str) -> str:
    """Why an interactive lane holds this issue now, or "" (ASK-4395).

    2026-11-10 12:40Z: ASK-4311 was queued for rung 1, which closes the PR on
    sana/<id>, opens a successor and requeues the ticket, while lane A
    (sana-ask4311, a live lane-mark.py marker) was merging that PR (#717) with
    --match-head-commit. The worker, the WIP release and ci-redrive read the
    marker; the ladder did not. linear-sync.py lane_marker is THE reader of the
    marker format, so it is reused here, not copied. FAIL CLOSED like ci-redrive's
    lane_live: a reader that cannot run holds the issue, because a skipped night
    is recoverable and a second writer on a lane's PR is not.
    """
    try:
        return _sync().lane_marker(issue, now=now())
    except Exception as exc:  # noqa: BLE001 - see FAIL CLOSED above
        return f"the lane rule could not run ({str(exc)[:80]}), so the issue is treated as held"


def ledger(op: list) -> bool:
    rc, out = run(LEDGER + [str(ATTEMPTS)] + op)
    if rc not in (0, 1):
        say(f"WARN attempts-ledger {' '.join(op)} exited {rc}: {out[:160]}")
        return False
    return True


def clear_caps(issue: str, draft: bool = True) -> bool:
    """False only when a spent ticket did not get its draft: the cap stays and the clear runs again."""
    for op in (["clear-capout", issue], ["clear-flag", issue, "count"],
               ["clear-flag", issue, "stuck_paged"], ["clear-conflict", issue],
               ["clear-drift", issue]):   # without it the worker hands the PR back at once: chief PR 1023 (ASK-3829)
        ledger(op)
    if draft and issue in SPENT_ISSUES:
        try:
            old = ticket(issue)["description"]
            new = _drafter().one_more_draft(old)
            if new != old and not lin("describe", issue=issue, text=new):
                raise RuntimeError("Linear refused the write")
        except Exception as exc:  # noqa: BLE001 - one ticket must not stop the run
            say(f"WARN {issue}: could not give one more draft ({str(exc)[:120]}); next run retries")
            return False
    return True


def answered(sigs: list) -> list:
    """The caps a rung answered, as recorded. A draft that was handed back and refused brings the same text,
    so the same signature: unmarked it read as a clear that had failed, for ever (PR #1950 round 1)."""
    return [s + "+given" if s.startswith("redraftcap:") else s for s in sigs]


# --- GitHub ---------------------------------------------------------------------

def _live_pr_head(slug: str, pr: dict | None) -> tuple[bool, str]:
    head = live_head(slug, pr["number"]) if pr else ""
    return bool(head), head


def _remote_branch_head(slug: str, branch: str) -> str:
    """The remote branch head, or "" when it is missing or cannot be read."""
    if not branch:
        return ""
    rc, out = run(GH + ["api", f"repos/{slug}/git/ref/heads/{branch}", "--jq", ".object.sha"])
    return out.strip() if rc == 0 else ""


def close_facts_now(state_id: str, issue: str, slug: str, pr: dict | None, row: dict,
                    rung_no: int, named: str = "", manual: bool = False,
                    decided_head: str = "", compared_head: str | None = None) -> dict:
    """The close rule's facts, read from GitHub at this moment."""
    ok, live = _live_pr_head(slug, pr)
    finished = finish_over(row, pr, slug)
    gate_ok = True
    if state_id in ("decide_due", "close_interrupted"):
        # The same rule close_gate applies, on the one head read above.
        gate_ok = bool(ok and finished and rung_no >= CLOSE_RUNG
                       and (not manual or named == "decide"))
    branch = str((pr or {}).get("headRefName") or "")
    return {"gate_ok": gate_ok, "live_head": live if ok else "",
            "decided_head": decided_head or "", "finish_over": finished,
            "compared_head": compared_head or "",
            "remote_head": _remote_branch_head(slug, branch) if ok else ""}


def close_pr(slug: str, pr: dict, note: str, compared_head: str | None = None,
             state_id: str = "", issue: str = "", row: dict | None = None,
             rung_no: int = 0, named: str = "", manual: bool = False,
             decided_head: str = "") -> bool:
    """The only close door. It asks the state table with facts read NOW.

    compared_head is for a superseded PR whose diff was already compared to
    main. Every other close says in its comment when no reviewer read the head.
    The branch is never deleted.
    """
    row = row or {}
    if not state_id:
        state_id = "superseded" if compared_head is not None else "decide_due"
    facts = close_facts_now(state_id, issue, slug, pr, row, rung_no, named, manual,
                            decided_head, compared_head)
    if not facts.get("live_head"):
        say(f"refused: the head of PR #{pr.get('number')} could not be read; it stays open")
        return False
    if facts.get("remote_head") != facts["live_head"]:
        say(f"refused: branch {pr.get('headRefName')} is at {facts.get('remote_head') or 'no readable head'}, "
            f"not the head {facts['live_head']} that was read; PR #{pr.get('number')} stays open")
        return False
    if state_id == "superseded" and facts["live_head"] != (compared_head or ""):
        say(f"refused: PR #{pr.get('number')} is at {facts['live_head']}, not the compared "
            f"head {compared_head}; it stays open and the head is judged at the next run")
        return False
    if state_id in ("decide_due", "close_interrupted"):
        if facts.get("decided_head") and facts["live_head"] != facts["decided_head"]:
            say(f"refused: PR #{pr.get('number')} is at {facts['live_head']}, not the head "
                f"{facts['decided_head']} the CLOSE was decided on; nothing is canceled, "
                "the saved CLOSE is dropped, and it stays open")
            return False
        if not facts.get("gate_ok"):
            say(f"refused: {close_gate(issue, pr, slug, row, rung_no, named, manual)}; it stays open")
            return False
    if not may_close(state_id, facts):
        say(f"refused: the {state_id} close rule is not met at {facts['live_head']}; it stays open")
        return False
    if state_id != "superseded" and not head_read(slug, facts["live_head"]):
        note += (f" No reviewer with tools has read this head, {facts['live_head']}; branch "
                 f"{pr.get('headRefName')} keeps its commits.")
    rc, _ = run(GH + ["pr", "close", str(pr["number"]), "-R", slug, "--comment", note])
    if rc != 0:
        say(f"WARN could not close PR #{pr['number']} in {slug}; it stays open")
    return rc == 0


# THE SUCCESSOR'S OWN PROOF (PR 866 rounds 1-2, ASK-5485). pr-review-agent.sh must tell
# the PR this ladder opened from a hand-made reopen. State written at end of run missed
# release(); a "Resumes #N." prefix existed on climb() only and named only the latest
# predecessor. Every successor goes through open_from_branch, so the tag is put on line
# one HERE, once, for every caller. The reviewer reads line one of the body for it.
LADDER_SUCCESSOR_TAG = "Ladder-successor: opened by cap-ladder.py"


# NO NEW PR AT A HEAD A CLOSED PR ALREADY HAD (ASK-7787). A new PR number at an unchanged
# head is the reopen-to-reset ASK-5485 ruled out, done by a script: its review state is
# keyed per PR, so the same sha was reviewed again. Measured 2026-12-21: 45 ladder
# successors in 14 days, 0 of the 21 that never moved off the old head merged; ASK-7323
# had PRs 1356, 1387, 1408 and 1412 at e9e6e3a8, the last two from paths with no open
# predecessor (rung 3 after the worker's WIP release, then a BLOCKED-ON re-entry). Every
# PR this script opens goes through open_from_branch, so the guard sits here, once.
def reviewed_head_pr(slug: str, branch: str):
    """(pr, head) of a closed PR whose head is the branch's head now; () when none; None on a gh fault."""
    rc, head = run(GH + ["api", f"repos/{slug}/commits/{branch}", "--jq", ".sha"])
    if rc != 0:
        return None
    head = head.strip()
    if not head:
        return ()
    # KEYED BY THE TICKET'S LANES, NOT THE ONE BRANCH (ASK-7814). A sha a closed PR on
    # sana/ask-N-<suffix> already had is the same reviewed work on sana/ask-N: the per-branch
    # read opened a PR there (verifier case E2, ASK-7323's two lanes). Every live lane gets
    # the same exact read, and a search by the head sha covers a lane whose branch is gone
    # or spelled sana/ASK-N. No newest-N window: a window misses an older lane's PR
    # (PR #1430 round 1, major).
    issue = issue_of_branch(branch)
    branches = [branch]
    if issue:
        rc, refs = run(GH + ["api", f"repos/{slug}/git/matching-refs/heads/{LANE_PREFIX}{issue.lower()}",
                             "--jq", ".[].ref"])
        if rc != 0:
            return None
        for ref in refs.splitlines():
            b = ref.strip().removeprefix("refs/heads/")
            if b and b not in branches and is_lane_branch(b, issue):
                branches.append(b)
    reads = ([["--head", b, "--limit", "30"] for b in branches]
             + ([["--search", head, "--limit", "30"]] if issue else []))
    rows = []
    for extra in reads:
        rc, out = run(GH + ["pr", "list", "-R", slug, "--state", "closed", *extra,
                            "--json", "number,headRefOid,headRefName,state"])
        if rc != 0:
            return None
        try:
            got = json.loads(out or "[]")
        except ValueError:
            return None
        rows += got if isinstance(got, list) else []
    for p in sorted(rows, key=lambda r: -int(r.get("number") or 0)):     # the newest names it
        name = p.get("headRefName") or ""
        if ((name == branch or (issue and is_lane_branch(name, issue))) and p.get("state") != "OPEN"
                and p.get("headRefOid") == head):
            return (int(p["number"]), head)
    return ()


def open_from_branch(slug: str, branch: str, title: str, body: str) -> tuple[bool, str]:
    """(ok, url). ok is False only when the branch holds work and the PR would not open."""
    body = LADDER_SUCCESSOR_TAG + "\n\n" + body
    rc, ahead = run(GH + ["api", f"repos/{slug}/compare/main...{branch}", "--jq", ".ahead_by"])
    # ONLY A 404 MEANS "NO BRANCH" (PR #662 review, major 2). Any other failure is
    # a gh or network fault, and reading it as "nothing to resume" cleared the cap
    # with no successor PR. So it is a refusal: the cap stays, the next run retries.
    if rc != 0:
        return ("404" in ahead or "Not Found" in ahead), ""
    if not ahead.strip().isdigit() or int(ahead) == 0:
        return True, ""        # the branch exists and holds nothing to resume
    seen = reviewed_head_pr(slug, branch)
    if seen is None:
        return False, ""       # a gh fault: the cap stays, the next run retries
    if seen:
        say(f"no new PR from {branch}: it is still at {seen[1][:10]}, the head PR #{seen[0]} "
            "already closed at; the next commit there opens one")
        return True, ""
    rc, out = run(GH + ["pr", "create", "-R", slug, "--head", branch, "--base", "main",
                        "--title", title, "--body", body])
    url = out.splitlines()[-1] if rc == 0 and out else ""
    m = re.search(r"/pull/(\d+)\s*$", url)
    if m:
        # A successor inherits the work's round count (ASK-6627), so the ladder's own PR
        # would be capped on arrival. This is the ladder's one raised round for it.
        try:
            raise_one_round(slug, m.group(1))
        except Exception as exc:  # the successor is open; say it, do not undo it
            print(f"WARN: successor raise not written for {url}: {exc}", file=sys.stderr)
    return (rc == 0), url


def _blob(slug: str, path: str, ref: str):
    """Blob sha of path at ref; "" when absent (404); None when gh failed for another reason."""
    rc, out = run(GH + ["api", f"repos/{slug}/contents/{path}?ref={ref}", "--jq", ".sha"])
    if rc == 0:
        return out.strip()
    return "" if "404" in out else None


def _files_at(slug: str, ref: str):
    """The files compare main...ref names, [] when it names none, None when gh failed."""
    rc, out = run(GH + ["api", f"repos/{slug}/compare/main...{ref}", "--jq", "[.files[].filename]"])
    if rc != 0:
        return None
    try:
        files = json.loads(out or "[]")
    except ValueError:
        return None
    return files if isinstance(files, list) else None


def _patches_on_main(slug: str, head: str) -> bool:
    """True only when every patch of head is on main and main still holds them.

    Runs in the target's own checkout, after fetching main and the head. No
    line, a "+" line, or any failed git answer is not proof.
    """
    path = _target_path(slug, targets())
    if not path:
        return False
    rc, _ = run(["git", "-C", path, "fetch", "--quiet", "origin", "main"], timeout=180)
    if rc != 0:
        return False
    rc, _ = run(["git", "-C", path, "fetch", "--quiet", "origin", head], timeout=180)
    if rc != 0:
        return False
    # git cherry skips merge commits, so a merge commit can hold the only copy
    # of a change while every non-merge patch is already upstream.
    rc, merges = run(["git", "-C", path, "rev-list", "--merges", f"origin/main..{head}"],
                     timeout=60)
    if rc != 0 or merges.strip():
        return False
    rc, out = run(["git", "-C", path, "cherry", "origin/main", head], timeout=60)
    if rc != 0:
        return False
    lines = [line for line in out.splitlines() if line.strip()]
    if not lines or not all(line.startswith("-") for line in lines):
        return False
    # A PATCH IN HISTORY IS NOT WHAT MAIN HOLDS NOW. A merge that was reverted keeps
    # its patch in main's log, so the PR that lands it again read as already on main
    # and was closed. The merge of this head must change nothing in main's tree.
    rc, merged = run(["git", "-C", path, "merge-tree", "--write-tree", "origin/main", head], timeout=60)
    rc2, tree = run(["git", "-C", path, "rev-parse", "origin/main^{tree}"], timeout=60)
    return rc == 0 and rc2 == 0 and bool(tree.strip()) and merged.strip() == tree.strip()


def pr_diff_on_main(slug: str, pr: dict) -> bool:
    """True only when content proves this PR's live head adds nothing to main.

    The head is the PR's live head sha, never its branch name. Two proofs:
    every file the PR touches is the same on main (a file deleted on both
    sides is the same; a failed blob read is not), or every patch is already
    on main. A failed gh, fetch or git answer keeps the PR open.
    """
    head = str((pr or {}).get("headRefOid") or "")
    if not head:
        return False
    files = _files_at(slug, head)
    if files is None:
        return False
    if not files:
        rc, ahead = run(GH + ["api", f"repos/{slug}/compare/main...{head}", "--jq", ".ahead_by"])
        return rc == 0 and ahead.strip() == "0"
    if len(files) > 100:
        return False
    same = True
    for f in files:
        a, b = _blob(slug, f, "main"), _blob(slug, f, head)
        if a is None or b is None:
            return False
        if a != b:
            same = False
    if same:
        return True
    return _patches_on_main(slug, head)


def _claim_flag(issue: str, flag: str) -> int:
    rc, _ = run(LEDGER + [str(ATTEMPTS), "claim-flag", issue, flag])
    return rc


def _progress_once(issue: str, flag: str, note: str) -> bool:
    """One linear-sync progress comment per flag. A failed post is retryable."""
    rc = _claim_flag(issue, flag)
    if rc == 1:
        return True
    if rc != 0:
        return False
    prc, _ = run(SYNC + ["progress", issue, note, "--agent", "sana"])
    if prc != 0:
        ledger(["clear-flag", issue, flag])
        return False
    return True


def _relation_ids(payload: dict) -> list:
    """Identifiers at the other end of a Linear "duplicate" relation.

    Only `relations` names the survivor. `inverseRelations` names tickets that
    are duplicates OF this one, so it is never the survivor.
    """
    found = []
    nodes = (payload or {}).get("relations")
    if isinstance(nodes, dict):
        nodes = nodes.get("nodes") or []
    if not isinstance(nodes, list):
        return found
    for node in nodes:
        if not isinstance(node, dict) or node.get("type") != "duplicate":
            continue
        ident = str(((node.get("relatedIssue") or {}).get("identifier")) or "")
        if ident and ident not in found:
            found.append(ident)
    return found


def _ticket_relations(issue: str):
    """The duplicate-relation payload for one ticket, or None when unreadable."""
    fixture = os.environ.get("CAP_LADDER_LINEAR_FIXTURE")
    try:
        if fixture:
            row = (json.loads(Path(fixture).read_text()) or {}).get(issue)
            if row is None:
                return None
            return {"relations": row.get("relations") or {},
                    "inverseRelations": row.get("inverseRelations") or {}}
        data = _sync().graphql(
            "query($id:String!){issue(id:$id){relations{nodes{type relatedIssue{identifier}} "
            "}inverseRelations{nodes{type issue{identifier}}}}}", {"id": issue})
        return data.get("issue") or {}
    except Exception as exc:  # noqa: BLE001 - a relation read is evidence, not a guess
        say(f"WARN could not read {issue}'s relations ({str(exc)[:120]}")
        return None


def duplicate_survivor(issue: str, t: dict) -> tuple[str, bool]:
    """(surviving ticket, relation_unreadable). No survivor is ("", False)."""
    ids = _relation_ids(t)
    if not ids and not (t.get("relations") or t.get("inverseRelations")):
        fresh = _ticket_relations(issue)
        if fresh is None:
            return "", True
        ids = _relation_ids(fresh)
    for ident in sorted(ids):
        if ticket(ident) is not None:
            return ident, False
    return "", False


def _reopen_for_finish(issue: str, pr: dict, slug: str, row: dict, state: dict,
                       reason: str) -> tuple[bool, str]:
    """Reopen a dead ticket to backlog once per PR/head, then leave one why comment.

    The state change and the comment are separate records: a state that landed
    and a comment that did not is retried as a comment, never as a second state
    change. Rung 4 then works the PR's own branch.
    """
    n = pr.get("number")
    head = str(pr.get("headRefOid") or "")
    branch = str(pr.get("headRefName") or "")
    key = f"{n}:{head}"
    mark = row.get("finish_reopen")
    if not (isinstance(mark, dict) and mark.get("key") == key):
        flag = f"finish-reopen-{n}-{head}"
        claimed = _claim_flag(issue, flag)
        if claimed not in (0, 1):
            return False, "the reopen could not be claimed"
        if claimed == 0 and not lin("state", issue=issue, type="backlog"):
            ledger(["clear-flag", issue, flag])
            return False, "Linear refused the reopen"
        mark = {"key": key, "pr": n, "head": head, "commented": False, "reason": reason}
        row["finish_reopen"] = mark
        state[issue] = row
        write_state(state)
    if not mark.get("commented"):
        note = (f"**Reopened by {JOB}**: PR #{n} on {branch} at {head} is still open "
                f"and its work is not on main. {reason} The ladder takes it from here.")
        rc, out = run(SYNC + ["progress", issue, note, "--agent", "sana"])
        if rc != 0:
            return False, f"the reopen comment could not be posted ({out[-120:]})"
        mark["commented"] = True
        state[issue] = row
        write_state(state)
    return True, "reopened"


def closed_ticket_pr(issue: str, t: dict, pr: dict, slug: str, apply: bool, report: list,
                     rung: int = 0, seen: dict | None = None, row: dict | None = None,
                     state: dict | None = None) -> str:
    """An OPEN capped PR whose ticket is closed: closed, retry, done, review or climb.

    The three close cases are:
      - the diff is already on main, so the PR is dead weight (superseded);
      - the ticket is canceled or duplicate, so the work was killed on purpose;
      - the ticket is completed but the work is not on main and three rungs are
        recorded, so the ladder reopens it and rung 4 finishes the same PR.
    Otherwise a completed ticket whose work has not landed climbs as usual.
    """
    st = t.get("state_type")
    row = row if isinstance(row, dict) else {}
    n = pr["number"]
    head = str(pr.get("headRefOid") or "")
    branch = str(pr.get("headRefName") or "")
    superseded = bool(slug and pr_diff_on_main(slug, pr))
    compared_head = head if superseded else None
    if superseded:
        why = f"{issue} is {st} in Linear and this PR's diff is already on main; superseded"
        state_id = "superseded"
    elif st == "completed":
        if rung < 3:
            say(f"{issue}: PR #{n} is open and capped but {issue} is {st} in Linear; the PR is the unit of "
                "work, so it is climbed anyway")
            return "climb"
        why = (f"{issue} is {st} in Linear, PR #{n} on {branch} at {head} is still open, "
               "and its work is not on main; the ladder reopens it for rung 4 (finish)")
        if seen is not None:
            seen.update(state="done_not_landed", note=why)
        if row is not None and not cap_states.tries_left(row, "done_not_landed", slug, pr):
            if seen is not None:
                seen["exhausted"] = True
            say(f"{issue}: {why}; its tries are used")
            return "done"
        if not apply:
            say(f"[dry] {issue}: would reopen it and take rung 4 (finish); {why}")
            return "done"
        ok, detail = _reopen_for_finish(issue, pr, slug, row, state if state is not None else {}, why)
        if not ok:
            if seen is not None:
                seen["reopen_failed"] = True
            say(f"{issue}: {why}; {detail}; the PR stays open")
            return "done"
        t["state_type"] = "backlog"
        say(f"{issue}: {why}; reopened, and rung 4 (finish) takes the same PR; the PR stays open")
        return "finish"
    else:
        if st == "canceled" and row and row.get("canceled_head"):
            ok_live, live = _live_pr_head(slug, pr)
            if not ok_live:
                if seen is not None:
                    seen.update(state="facts_unreadable",
                                note=f"the head of PR #{n} could not be read")
                return "retry"
            if live != str(row.get("canceled_head")):
                pr = dict(pr, headRefOid=live)
                head = live
                why = (f"{issue} was canceled by a CLOSE decided at {row.get('canceled_head')}, "
                       f"but PR #{n} is at {live}, a head no decision saw; its work is not on main")
                if seen is not None:
                    seen.update(state="done_not_landed", note=why)
                if not apply:
                    say(f"[dry] {issue}: would reopen it and take rung 4 (finish); {why}")
                    return "done"
                ok, detail = _reopen_for_finish(issue, pr, slug, row, state if state is not None else {}, why)
                if not ok:
                    if seen is not None:
                        seen["reopen_failed"] = True
                    say(f"{issue}: {why}; {detail}; the PR stays open")
                    return "done"
                t["state_type"] = "backlog"
                say(f"{issue}: {why}; reopened, and rung 4 (finish) takes the same PR; the PR stays open")
                return "finish"
        why = (f"{issue} is {st} in Linear (the work was killed on purpose) and the PR's work is not on main; "
               f"branch {branch} at {head}; the ladder does not resume it")
        state_id = "ticket_canceled"
    if seen is not None:
        seen.update(state=state_id, note=why)
    if row is not None and not cap_states.tries_left(row, state_id, slug, pr):
        if seen is not None:
            seen["exhausted"] = True
        return "retry"
    if not apply:
        say(f"[dry] {issue}: would close PR #{n}: {why}")
        return "retry"
    if state_id == "ticket_canceled":
        fresh = ticket(issue)
        if fresh is None:
            note = f"{issue} could not be read from Linear right before the close"
            if seen is not None:
                seen.update(state="facts_unreadable", note=note)
            say(f"{issue}: {note}; the PR stays open")
            return "retry"
        fresh_state = fresh.get("state_type")
        if fresh_state not in ("canceled", "duplicate"):
            note = f"{issue} is {fresh_state} in Linear on the fresh read, not canceled or duplicate"
            if seen is not None:
                seen.update(note=note)
            say(f"{issue}: {note}; the PR stays open")
            return "retry"
        if fresh_state == "duplicate":
            survivor, relation_unreadable = duplicate_survivor(issue, fresh)
            if relation_unreadable:
                note = f"the duplicate relation for {issue} could not be read"
                if seen is not None:
                    seen.update(state="facts_unreadable", note=note)
                say(f"{issue}: {note}; the PR stays open")
                return "retry"
            if not survivor:
                note = f"{issue} is duplicate but its surviving ticket could not be read"
                if seen is not None:
                    seen.update(note=note)
                say(f"{issue}: {note}; the PR stays open")
                return "retry"
            flag = f"duplicate-note-{n}-{head}"
            note = (f"PR #{n} on {branch} at {head} belongs to {issue}, which is a duplicate of "
                    f"{survivor}; the PR closes and the branch is kept.")
            if not _progress_once(survivor, flag, note):
                if seen is not None:
                    seen.update(note=f"the surviving ticket {survivor} could not be commented")
                say(f"{issue}: the comment to {survivor} did not land; the PR stays open and the next run retries")
                return "retry"
            st = fresh_state
            why = (f"{issue} is duplicate of {survivor} in Linear and the PR's work is not on main; "
                   f"branch {branch} at {head}; the ladder does not resume it")
        elif fresh_state == "canceled":
            why = (f"{issue} is canceled in Linear (the work was killed on purpose) and the PR's work "
                   f"is not on main; branch {branch} at {head}; the ladder does not resume it")
    if close_pr(slug, pr, f"Closed by {JOB}: {why}. Branch {branch} at {head} is kept. "
                           "Reopen this PR to undo.",
                compared_head=compared_head, state_id=state_id, issue=issue,
                row={"history": []}, rung_no=0):
        say(f"{issue}: closed PR #{n}: {why}")
        return "closed"
    say(f"{issue}: {why}, but PR #{n} was not closed; it stays open and the next run retries")
    return "retry"


def changed_on_main(slug: str, since_sha: str) -> list:
    if not since_sha:
        return []
    rc, out = run(GH + ["api", f"repos/{slug}/compare/{since_sha}...main", "--jq", "[.files[].filename]"])
    try:
        return json.loads(out) if rc == 0 and out else []
    except ValueError:
        return []


def main_sha(slug: str) -> str:
    rc, out = run(GH + ["api", f"repos/{slug}/commits/main", "--jq", ".sha"])
    return out.strip() if rc == 0 else ""


def branch_files(slug: str, branch: str) -> list:
    rc, out = run(GH + ["api", f"repos/{slug}/compare/main...{branch}", "--jq", "[.files[].filename]"])
    try:
        return json.loads(out) if rc == 0 and out else []
    except ValueError:
        return []


def model_fp() -> str:
    """The worker's runner and model config, as one fingerprint (event d)."""
    fixed = os.environ.get("CAP_LADDER_MODEL_FP")
    if fixed:
        return fixed
    parts = []
    try:
        parts.append(str(json.loads((HOME / ".claude/settings.json").read_text()).get("model")))
    except (OSError, ValueError):
        parts.append("?")
    try:
        parts += [l for l in (HERE / "linear-worker.sh").read_text().splitlines()
                  if l.startswith(("CODEX_CMD=", "SECOND_RUNNER_FALLBACK="))]
    except OSError:
        pass
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


# --- the RCA and the decision ---------------------------------------------------

# SPLIT stays in the alternation so the LAST decision line still wins: an
# answer that ends in DECISION: SPLIT is refused for what it is, never read as an
# earlier CLOSE quoted in a STOP bullet.
DECISION_RE = re.compile(r"^\s*DECISION:\s*(SPLIT|CLOSE|BLOCKED-ON)\b[ \t]*(.*)$", re.M)

# ONE PLACE FOR MARKDOWN (ASK-6025). claude-fable-5-2 bolds its labels. Every
# parser reads the answer only after this pass, so the regexes stay plain. It
# strips line-leading quote/heading/list markers, emphasis at a label, at a
# value's ends and on the DECISION line around each word (its value is keywords,
# ids and URLs). It never touches the middle of a value, so a title naming
# __init__.py keeps it.
_EMPH = r"(?:[*_`]+)"
_LEAD = re.compile(r"^[ \t]*(?:(?:>|#{1,6}|[-*+]|\d+[.)])[ \t]+)+")
_LABEL = re.compile(r"^(?P<lead>[*_`]+)?(?P<name>[A-Z][A-Z-]+)(?P<close>[*_`]+)?[ \t]*:(?P<post>[*_`]+)?[ \t]*")
_WORD_EMPH = re.compile(r"(?<!\S)" + _EMPH + r"|" + _EMPH + r"(?!\S)")


def _peel(part: str, open_run: str = "") -> str:
    """One value part without its wrapping. `open_run` is a run the label opened
    and never closed (`**SUBTICKET: b**`); its closer is dropped from the end.
    Otherwise only a BALANCED pair is dropped, so `run y` stays code."""
    part = part.strip()
    if open_run and part.endswith(open_run):
        part = part[:-len(open_run)].rstrip()
    vm = re.match(_EMPH, part)
    if vm and len(part) > 2 * len(vm.group(0)) and part.endswith(vm.group(0)):
        part = part[len(vm.group(0)):-len(vm.group(0))].strip()
    return part


def normalize_answer(text: str) -> str:
    out = []
    for line in (text or "").splitlines():
        s = _LEAD.sub("", line)
        m = _LABEL.match(s)
        if m:
            name, value = m.group("name"), s[m.end():]
            # The label's own run opened and never closed: it wraps the value too.
            open_run = m.group("lead") if m.group("lead") and not (m.group("close") or m.group("post")) else ""
            value = _peel(value, open_run)
            if name == "DECISION":
                value = _WORD_EMPH.sub("", value)
            s = "%s: %s" % (name, value)
        out.append(s)
    return "\n".join(out)


def last_decision(text: str):
    """The DECISION line the prompt asks for. DECIDE_ASK comes after the five
    sections, so the answer's own decision is its LAST one; a STOP bullet that
    names a decision not to repeat must not outrank it (PR #958 round 2)."""
    found = list(DECISION_RE.finditer(text or ""))
    return found[-1] if found else None
PATH_RE = re.compile(r"[\w./-]+\.(?:py|sh|json|md|plist|yml|yaml|ts|js)\b")


def rca(issue: str, kind: str, why: str, pr: dict | None, slug: str, decide: str = "") -> tuple[str, str]:
    """(path, text) of a fresh RCA. Empty when Fable produced none."""
    argv = FABLE + ["--kind", "rca", "--issue", issue, "--site", kind, "--reason", why, "--json"]
    if decide:
        argv += ["--decide", decide]
    if pr:
        argv += ["--pr", str(pr["number"]), "--branch", pr["headRefName"], "--repo-args", f"-R {slug}"]
    rc, out = run(argv, timeout=600)
    try:
        path = (json.loads(out.splitlines()[-1]) if out else {}).get("rca_path") or ""
    except (ValueError, IndexError):
        path = ""
    try:
        return path, Path(path).read_text() if path else ""
    except OSError:
        return path, ""


def section(text: str, name: str) -> str:
    m = re.search(rf"^{name}:\s*(.+)$", text or "", re.M)
    return m.group(1).strip() if m else ""


def waits_for_itself(issue: str, target: str) -> bool:
    """Is the blocker the ticket itself, or a PR of its own?

    ASK-8339: four tickets (ASK-3866, ASK-7012, ASK-7495 and ASK-7898) were held for a week until their own PRs closed.
    pr-owner.py leaves such a PR to this ladder, and this ladder waited for the PR. An unreadable PR is not called its own."""
    if target.strip() == issue:
        return True
    m = re.fullmatch(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)", target.strip())
    if not m:
        return False
    rc, out = run(GH + ["pr", "view", m.group(2), "-R", m.group(1), "--json", "headRefName,title"])
    try:
        pr = json.loads(out) if rc == 0 else None
    except ValueError:
        pr = None
    return isinstance(pr, dict) and issue_of_pr(pr.get("headRefName") or "", pr.get("title") or "") == issue


def check_blocker(arg: str, tgts: list) -> tuple[str, str]:
    """(kind, why_refused). kind is ticket, pr or founder; why is "" when valid.

    THE FOUNDER'S QUESTION IS THE RULE: "what happens if nothing changed? the
    ticket just stays?" A blocker nobody owns is a ticket that just stays, so it
    is refused HERE, when the decision is written, and the agent is asked again.
    """
    arg = arg.strip()
    if re.fullmatch(r"ASK-\d+", arg):
        t = ticket(arg)
        if not t:
            return "ticket", f"{arg} could not be read"
        if t.get("state_type") not in OPEN_TYPES:
            return "ticket", f"{arg} is already {t.get('state_type')}"
        if not owned_open(t):
            return "ticket", f"{arg} has no owner:* label, so nothing would ever close it"
        return "ticket", ""
    m = re.fullmatch(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)", arg)
    if m:
        if m.group(1) not in {t["slug"] for t in tgts if not t.get("reviewed_only")}:
            return "pr", f"{m.group(1)} is not a fleet repo, so pr-owner.py (ASK-3962) does not own it"
        rc, st = run(GH + ["pr", "view", m.group(2), "-R", m.group(1), "--json", "state", "--jq", ".state"])
        return "pr", "" if rc == 0 and st.strip() == "OPEN" else f"PR {arg} is not open"
    # NO LENGTH BOUND HERE (PR #687 review, major 1). This read `\S.{0,300}`, so a
    # well-formed ask with one sentence of reasoning (347 chars) was refused as
    # "free text", defaulted to SPLIT, filed a sub-ticket and closed the parent
    # Completed, and the founder was never asked. DECISION_RE already holds the
    # answer to one line; status_add's ASK_CHARS is the one bound, and it clips
    # with a marker instead of refusing.
    if re.fullmatch(r"FOUNDER-DECISION:\s*(spend|access|outside):\s*\S.*", arg, re.I):
        return "founder", ""
    # TWO FAULTS, TWO MESSAGES (PR #687 round 2, minor). "spend:" with nothing
    # after it, or "spend approve" with no colon, names an allowed kind; calling
    # it "no allowed kind" sent the reader to the wrong fix.
    # "names its kind but no ask" was wrong for "outside reach: email the vendor"
    # (round 3 nit): the ask is there, the kind is mistyped. The form is the fault.
    if re.match(r"FOUNDER-DECISION:\s*(spend|access|outside)\b", arg, re.I):
        return "free", (f"'{arg[:80]}' starts with an allowed kind but is not in the form "
                        "FOUNDER-DECISION: <spend|access|outside>: <the one-line ask>")
    if re.match(r"FOUNDER-DECISION:", arg, re.I):
        return "free", f"'{arg[:80]}' is a FOUNDER-DECISION of no allowed kind: it must name spend, access or outside"
    return "free", f"'{arg[:80]}' is free text, not an owned ticket, a fleet PR or a FOUNDER-DECISION"


def validated_decision(ask, parse, label: str, again_for: str, default, say_fn=None) -> dict | None:
    """THE ONE VALIDATED-DECISION LOOP. Ask, validate, ask once more, then default.

    Two callers: decide() below, and linear-route-decide.py (ASK-3959 stage 2),
    which loads this file for it. ONE LOOP ON PURPOSE: the brief for stage 2 said
    "do not write a second one", because two copies of "refuse, ask again, then
    default" drift, and the founder's rule they both carry ("what happens if
    nothing changed? the ticket just stays?") is the part that must not drift.

    ask(attempt, refused) -> (path, text). Attempt 1 is the open question,
      attempt 2 the narrowed one. An empty text on attempt 1 means no answer at
      all, and returns None: that is a failed call, never a decision.
    parse(text, attempt) -> (decision dict, "") when valid, else (None, why).
    default(path, text, refused) -> the decision two refusals land on.
    say_fn: the caller's own log line, so another job's log does not read "cap-ladder".
    """
    say_fn = say_fn or say
    path, text = ask(1, [])
    if not text:
        return None
    refused = []
    for attempt in (1, 2):
        d, no = parse(text, attempt)
        if d is not None:
            return {**d, "rca": path, "text": text, "refused": refused}
        refused.append(no)
        say_fn(f"{label}: decision refused ({no}); asking again for {again_for} only")
        if attempt == 1:
            path2, text2 = ask(2, refused)
            if text2:
                path, text = path2, text2
    return default(path, text, refused)


def decide(issue: str, kind: str, why: str, pr: dict | None, slug: str, tgts: list) -> dict | None:
    """One validated decision, or None when Fable answered nothing at all.

    The ladder files no ticket. SPLIT is refused by name. CLOSE needs an
    EVIDENCE line; BLOCKED-ON names an owned blocker. Two unusable answers land
    on kind NONE: the PR stays open, the row goes red, and no history is added.
    """
    def ask(attempt: int, refused: list) -> tuple[str, str]:
        # Both asks carry the same decision value. The second one's --reason keeps
        # the cap reason and adds the refusal, so the agent can answer the objection.
        reason = f"{why}; {'; '.join(refused)}" if attempt == 2 and refused else why
        path, text = rca(issue, kind, reason, pr, slug, decide="any")
        return path, normalize_answer(text)

    def parse(text: str, _attempt: int) -> tuple[dict | None, str]:
        m = last_decision(text)
        d = m.group(1) if m else ""
        if d == "SPLIT":
            return None, "SPLIT is not an option any more"
        if d == "CLOSE":
            evidence = section(text, "EVIDENCE")
            if not evidence:
                return None, "CLOSE needs an EVIDENCE: line with a command and what it printed"
            return {"kind": d, "evidence": evidence}, ""
        if d == "BLOCKED-ON":
            bkind, no = check_blocker(m.group(2), tgts)
            if not no and waits_for_itself(issue, m.group(2)):
                no = f"{m.group(2).strip()} is {issue}'s own: it moves only when {issue} moves, so that wait never ends"
            if not no:
                return {"kind": d, "target": m.group(2).strip(), "target_kind": bkind}, ""
            return None, no
        return None, "no DECISION line"

    return validated_decision(
        ask, parse, issue, "CLOSE or BLOCKED-ON",
        lambda path, text, refused: {"kind": "NONE", "rca": path, "text": text,
                                     "refused": refused})


CLOSE_FLAG = "close_reason_posted"
PR_UNCLOSED = "RED: the cancel landed but the PR did not close"


def apply_decision(issue: str, d: dict, t: dict, pr: dict | None, slug: str, r: int, row: dict,
                   state_id: str = "", decided_head: str = "", state: dict | None = None) -> str:
    branch = (pr or {}).get("headRefName") or f"{LANE_PREFIX}{issue.lower()}"
    rca_ref = d.get("rca") or "none"
    if d["kind"] == "CLOSE":
        state_id = state_id or ("close_interrupted" if row.get("pending_close") else "decide_due")
        decided_head = decided_head or str(d.get("decided_head") or "")
        # CHECK BEFORE THE CANCEL. close_pr is the last guard too, but a cancel
        # that landed first would leave a closed ticket beside an open PR.
        if pr:
            facts = close_facts_now(state_id, issue, slug, pr, row, r, "", False, decided_head)
            live = facts.get("live_head") or ""
            if decided_head and live and live != decided_head:
                row.pop("pending_close", None)
                row.pop("pending_close_head", None)
                return (f"{issue}: CLOSE refused: PR #{pr['number']} is at {live}, not the head "
                        f"{decided_head} the CLOSE was decided on; nothing canceled, the saved CLOSE "
                        "is dropped, the PR stays open, the cap stays and the next run retries")
            if not may_close(state_id, facts):
                return (f"{issue}: CLOSE refused: the {state_id} close rule is not met at "
                        f"{live or 'an unreadable head'}; nothing canceled, the PR stays open, "
                        "the cap stays and the next run retries")
        # SAVE THE DECIDED HEAD BEFORE THE CANCEL. If the close then loses a
        # head race, the next run must not close a head no decision saw.
        saved_canceled_head = False
        if pr and decided_head:
            row["canceled_head"] = decided_head
            saved_canceled_head = True
            if state is not None:
                state[issue] = row
                write_state(state)
        # THE ORDER IS THE CONTRACT: reason once, then cancel, then the PR, then
        # the clears (rca-ask5802-three-rounds-2026-11-27.md). Both results were
        # dropped, so a failed post left a reasonless cancel and a failed cancel
        # still cleared the cap (PR #893 rounds 2-3). After each failure the
        # cap stays, so the next run retries: a failed post posts again, a
        # failed cancel does not (the flag), and no PR closes for a cancel that
        # did not land.
        rc, _ = run(LEDGER + [str(ATTEMPTS), "claim-flag", issue, CLOSE_FLAG])
        if rc not in (0, 1):
            return f"{issue}: CLOSE could not record its reason flag; nothing canceled, the next run retries"
        evidence = (d.get("evidence") or "")[:300]
        if rc == 0:
            prc, out = run(SYNC + ["progress", issue,
                                   f"**Canceled by {JOB}** after rung {r}: wrong premise or obsolete "
                                   f"work. Reason: RCA {rca_ref}. EVIDENCE: {evidence}. Reopen to undo.",
                                   "--agent", "sana"])
            if prc != 0:
                ledger(["clear-flag", issue, CLOSE_FLAG])
                return f"{issue}: CLOSE could not post its reason ({out[-120:]}); nothing canceled, the next run retries"
        if not lin("state", issue=issue, type="canceled"):
            if saved_canceled_head:
                row.pop("canceled_head", None)
                if state is not None:
                    state[issue] = row
                    write_state(state)
            return f"{issue}: CLOSE posted its reason but the cancel failed; the cap stays and the next run retries"
        # A PR THAT WOULD NOT CLOSE IS RED, NOT SILENT (PR #899 round 1, finding
        # 4). The ticket is canceled, so no later run revisits it; pr-owner.py
        # closes a canceled ticket's PR (close-comment), and the report says so.
        unclosed = bool(pr) and not close_pr(
            slug, pr, f"Closed by {JOB}: {issue} CLOSE on cap ladder rung {r}. "
                      f"Branch {pr['headRefName']} is kept. RCA: {rca_ref}. EVIDENCE: {evidence}",
            state_id=state_id, issue=issue, row=row, rung_no=r, decided_head=decided_head)
        ledger(["clear-flag", issue, CLOSE_FLAG])
        clear_caps(issue, draft=False)
        if unclosed:
            return (f"{issue}: CLOSE (Canceled, RCA {rca_ref}); {PR_UNCLOSED} #{pr['number']}. pr-owner.py "
                    f"owns it next: it closes a canceled ticket's PR, but merges one already approved and green")
        return f"{issue}: CLOSE (Canceled, RCA {rca_ref})"
    if d["kind"] == "BLOCKED-ON":
        # The hold goes on FIRST: if it does not land, nothing is cleared,
        # so the cap record still keeps the worker off and the next run retries.
        if not ledger(["claim-flag", issue, HOLD_FLAG]):
            return f"{issue}: BLOCKED-ON could not set the hold; the cap stays and the next run retries"
        target = d["target"]
        if d["target_kind"] == "ticket":
            lin("relate", blocker=target, blocked=issue)
        if d["target_kind"] == "founder":
            d["ask_id"] = status_add(issue, "founder-decision", target.split(":", 1)[1].strip(), rca_ref)
        pr_open = ""
        if pr:
            # A HOLD DOES NOT NEED THE PR CLOSED (findings 9, and a BLOCKED-ON
            # at rung decide). The PR and its branch stay as they are.
            pr_open = f" PR #{pr['number']} stays open."
        clear_caps(issue, draft=False)    # a rewritten description would end the hold as its event
        row["snapshot"] = {"desc_hash": t.get("desc_hash"), "model_fp": model_fp(), "main_sha": main_sha(slug),
                           "branch": branch,
                           "files": sorted(set(branch_files(slug, branch)) | set(PATH_RE.findall(d.get("text") or "")))}
        row["held"] = True
        run(SYNC + ["progress", issue, f"**BLOCKED-ON {target}** (cap ladder rung {r}). Held by {JOB}: it "
                    f"re-enters when the blocker closes, a file it touched or its RCA names changes on main, "
                    f"its description changes, or the worker's model config changes. RCA: {rca_ref}." + pr_open,
                    "--agent", "sana"])
        return f"{issue}: BLOCKED-ON {target} (held)." + pr_open
    return f"{issue}: {d.get('kind')} is not a decision this ladder applies"


def event_for(issue: str, row: dict, t: dict, slug: str, fleet_groups: dict | None = None) -> str:
    """The event that releases a held ticket, or "".

    `fleet_groups` is this run's fleet_refusal_groups(), or None when the worker
    log was not read (then no fleet-refusal hold is released on its account).
    """
    d, snap = row.get("decision") or {}, row.get("snapshot") or {}
    target = d.get("target", "")
    if waits_for_itself(issue, target):
        return f"(f) {target} is its own, so nothing else would ever close it"
    if d.get("target_kind") == "ticket":
        bt = ticket(target)
        if bt and bt.get("state_type") not in OPEN_TYPES:
            return f"(a) blocker {target} closed"
    # A FLEET-REFUSAL HOLD ENDS WITH ITS GROUP (ASK-7774). Its blocker is a fleet
    # alert ticket, which the worker never builds (is_fleet_alert), so waiting for
    # it to close ended only by accident: ASK-7494 sat on ASK-7774 after the
    # linear-identity refusals stopped, ASK-7574 and ASK-7741 on ASK-7814.
    check = d.get("fleet_check")
    if check and fleet_groups is not None and check not in fleet_groups:
        return (f"(e) the {check} refusal is no longer fleet-wide "
                f"(under {FLEET_MIN_TICKETS} tickets in {FLEET_WINDOW_HOURS}h on one cause)")
    # RELEASE BY MEMBERSHIP (ASK-7814): the group can stand on other tickets after this
    # one's refusal aged out or stopped matching; then this hold waits on nothing of its own.
    if check and fleet_groups is not None and issue not in fleet_groups.get(check, []):
        return (f"(e) {issue} is no longer in the {check} refusal group "
                f"({', '.join(fleet_groups[check])} still are)")
    elif d.get("target_kind") == "pr":
        m = re.fullmatch(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)", target)
        if m:
            rc, st = run(GH + ["pr", "view", m.group(2), "-R", m.group(1), "--json", "state", "--jq", ".state"])
            if rc == 0 and st.strip() != "OPEN":
                return f"(a) blocker {target} closed"
    elif d.get("target_kind") == "founder":
        if ask_resolved(d.get("ask_id", "")):
            return "(a) the founder decision is resolved in the status file"
    hit = sorted(set(changed_on_main(slug, snap.get("main_sha", ""))) & set(snap.get("files") or []))
    if hit:
        return f"(b) {hit[0]} changed on origin/main"
    if snap.get("desc_hash") and t.get("desc_hash") != snap["desc_hash"]:
        return "(c) its description changed"
    if snap.get("model_fp") and model_fp() != snap["model_fp"]:
        return "(d) the worker's model config changed"
    return ""


# --- rungs 1 to 3: a change, then continue --------------------------------------

def rung_name(r: int) -> str:
    return RUNG_NAMES.get(r, "decide")


def _entry_pr_marks(entry: dict) -> set[str]:
    """The PR numbers one history row names. new_pr is a URL, pr is a number."""
    marks: set[str] = set()
    if not isinstance(entry, dict):
        return marks
    for key in ("pr", "new_pr"):
        value = entry.get(key)
        if value is None or value == "":
            continue
        m = re.search(r"/pull/(\d+)", str(value))
        if m:
            marks.add(m.group(1))
        elif re.fullmatch(r"\d+", str(value).strip()):
            marks.add(str(value).strip())
    return marks


def _row_slug(row: dict, pr: dict | None, slug: str = "") -> str:
    if slug:
        return slug
    if isinstance(pr, dict) and pr.get("slug"):
        return str(pr["slug"])
    if (row or {}).get("slug"):
        return str(row["slug"])
    for entry in reversed((row or {}).get("history") or []):
        if isinstance(entry, dict) and entry.get("slug"):
            return str(entry["slug"])
    if isinstance(pr, dict):
        m = re.search(r"github\.com/([^/\s]+/[^/\s]+)/pull/\d+", str(pr.get("url") or ""))
        if m:
            return m.group(1)
    return ""


def finish_taken(row: dict, pr: dict | None, slug: str = "") -> bool:
    """True only when a finish-runs.jsonl row says this PR's finish ran.

    A history row named finish is a request, not proof (finding-13). The
    append-only finish record is written by the finish-record verb.
    """
    n = (pr or {}).get("number")
    slug = _row_slug(row, pr, slug)
    if n is None:
        return False
    if slug:
        return bool(finish_ran_record(finish_runs_path(), slug, n))
    # A caller without the slug (an old row, a direct unit call) still gets the
    # record's answer; the PR number and the ran/run-id proof are required.
    try:
        lines = finish_runs_path().read_text().splitlines()
    except OSError:
        return False
    for raw in lines:
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if (isinstance(rec, dict) and str(rec.get("pr")) == str(n)
                and rec.get("outcome") == "ran"
                and (rec.get("run_id") or rec.get("run id"))):
            return True
    return False


# A FINISH THAT NEVER RUNS HAS AN END. The close waits for a finish run, and a request is no
# run (finding-13). With no limit a PR whose finish never started was asked for at rung 4 for
# ever, or stood still at one head. So each ask is counted on the branch, whatever head it is
# on, and the FINISH_TRIES-th one with no run record is the last: decide follows.
def finish_asks(row: dict, slug: str, pr: dict | None) -> int:
    return int(((row or {}).get("finish_asks") or {}).get(read_key(slug, pr or {}), 0) or 0)


def finish_over(row: dict, pr: dict | None, slug: str = "") -> bool:
    """True when finish ran on this PR, or was asked for FINISH_TRIES times and never ran."""
    return finish_taken(row, pr, slug) or finish_asks(row, _row_slug(row, pr, slug), pr) >= FINISH_TRIES


def next_rung(row: dict, pr: dict | None, merged_at: str, slug: str = "") -> int:
    """The next rung, with rung 4 repeated until finish ran or its asks are used."""
    r = branch_rung(row, pr, merged_at) + 1
    if r < CLOSE_RUNG - 1 or finish_taken(row, pr, slug):
        return r
    return max(r, CLOSE_RUNG) if finish_over(row, pr, slug) else CLOSE_RUNG - 1


def close_gate(issue: str, pr: dict | None, slug: str, row: dict, rung_no: int,
               named: str, manual: bool) -> str:
    """Return "" or the refusal for a rung that can close the PR.

    The scheduled run takes decide once finish ran on this PR or its asks are used;
    a hand run (--issue) also needs --rung decide. An unread head is climb()'s matter:
    one read, then one pass per branch (ASK-7786).
    """
    if rung_no < CLOSE_RUNG:
        return ""
    n = (pr or {}).get("number")
    if not finish_over(row, pr, slug):
        return (f"refused: rung 4 (finish) has not run on PR #{n}; a rung that can close "
                "a PR never runs before it")
    if manual and named != "decide":
        return (f"refused: the next rung is decide and it can close PR #{n}; "
                "pass --rung decide to take it")
    return ""


def _read_start_spent(issue: str, slug: str, pr: dict) -> bool:
    """A head nobody read, and the worker's one review start there is used: chief PR 1204 (ASK-3829).

    A red REQUIRED check is the worker's repair (its next_actor asks the same); any other red one is nobody's.
    """
    head, ci = pr["headRefOid"], _approved_waits().ci_word(pr.get("statusCheckRollup"))
    if (read_ledger().get(issue) or {}).get(f"gate20_review_pr{pr['number']}_{head[:12]}") is not True \
            or head_read(slug, head):
        return False
    if ci != "red":
        return True
    try:
        rows = json.loads(run(GH + ["pr", "checks", str(pr["number"]), "-R", slug, "--required", "--json", "name,bucket"])[1])
        return not _load_cap_states("ci_red").any_ci_red({r["name"]: r["bucket"] for r in rows})   # as required_red does
    except (ValueError, TypeError, KeyError):
        return False


def _no_mover_after_rung(issue: str, pr: dict | None, row: dict, sigs: list, slug: str = "") -> bool:
    """A rung below finish was taken at this head, on a branch no worker run serves.

    linear-worker.sh works sana/<id> only, and pr-owner.py's one action for a capped PR
    on another branch is a close. So nothing would ever move the head: the next step is
    finish, which works this PR on its own branch. A live lane is held before this.
    Nor does a worker run serve an approval with no second reader left (_no_read_left): it reads
    the first review, hands the PR back as approved, and rung 1 waited for ever (ASK-3829).
    Nor a head whose review start is used (_read_start_spent): the next step reads it first.
    """
    head = str((pr or {}).get("headRefOid") or "")
    branch = str((pr or {}).get("headRefName") or "")
    if not head or not sigs or any(x.startswith("attempts:") for x in sigs):
        return False
    if branch.lower() == f"{LANE_PREFIX}{issue.lower()}" and not (
            slug and (_read_start_spent(issue, slug, pr) or _no_read_left(
                _record_at(REVIEWS / f"{slug.replace('/', '_')}__pr-{pr['number']}.verdict.json", head), head, slug, pr["number"]))):
        return False
    here = [e for e in row.get("history") or []
            if isinstance(e, dict) and e.get("head") == head
            and (str(e.get("pr")) == str(pr.get("number")) or e.get("branch") == branch or not e.get("pr"))]
    # A rung taken on an older PR bought its round for this head: climb() waits on that
    # entry too, so it counts here or that wait never ends.
    last = (row.get("history") or [{}])[-1]
    if not here and isinstance(last, dict) and last.get("round_pr") == pr.get("number") \
            and last.get("round_head") == head:
        here = [last]
    return bool(here) and all(int(e.get("rung") or 0) < 4 for e in here)


WAIT_KEY = "waits_for_rework"


def waited_out(row: dict, slug: str, pr: dict | None, rung: int) -> bool:
    """True when a wait from the finish rung on has used its runs at this head.

    Rungs 1 to 3 keep waiting: a slow worker queue must not climb a PR nobody worked on.
    From finish on the ladder has to end, so the wait counts as a run that did not come.
    """
    return int(rung or 0) >= CLOSE_RUNG - 1 and not cap_states.tries_left(row, WAIT_KEY, slug, pr)


def next_step_line(r: int) -> str:
    if r < 4:
        return f"If this caps again, {JOB} takes rung {r + 1} ({rung_name(r + 1)}) at its next run."
    if r == 4:
        return (f"If this caps again, {JOB} takes rung 5 (decide): CLOSE with an EVIDENCE line, or "
                "BLOCKED-ON an owned blocker. It can close the PR. The scheduled run takes it once "
                "finish ran on this PR or its asks are used; a hand run needs --rung decide.")
    return (f"If this caps again, {JOB} takes decide again: CLOSE with an EVIDENCE line, or "
            "BLOCKED-ON an owned blocker. The scheduled run takes it once finish ran on this PR "
            "or its asks are used; a hand run needs --rung decide.")


def late_lane(issue: str, rung: int, report: list, during: str = "the RCA") -> str:
    """The lane check again, after the Fable call and before the ladder's own writes.

    PR #732 round 1, major: main() read the marker once, then rca() ran Fable for
    up to 600s before the PR close. A lane-mark.py start in that window was
    invisible, and its PR was closed. What has landed by now is the RCA spend and
    the RCA comment fable-escalate.py posts on the ticket. The PR close, the
    successor, the clears, the requeue and the rung have not. The report row
    matches the early check's (PR #732 round 2, minor).
    """
    held_by = lane_hold(issue)
    if not held_by:
        return ""
    report.append({"issue": issue, "rung": rung, "waiting_on": held_by})
    return (f"{issue}: {held_by}, which appeared while {during} ran; nothing was closed, opened or "
            "requeued, and the rung is not spent")


def step0_capout(entry: dict) -> bool:
    """A capout step 0 wrote itself (linear-worker.sh writes "step 0: ...")."""
    return str((entry or {}).get("capout_why") or "").startswith("step 0:")


NO_RUNG = "no rung spent"


def last_merge(slug: str, issue: str) -> str | None:
    """Newest mergedAt of a merged PR, "" for none, None when the read failed."""
    rc, out = run(GH + ["pr", "list", "-R", slug, "--state", "merged", "--search", issue,
                        "--limit", "20", "--json", "number,title,headRefName,mergedAt"])
    if rc != 0 or not (out or "").strip():
        return None
    try:
        rows = json.loads(out)
    except ValueError:
        return None
    if not isinstance(rows, list) or any(not isinstance(p, dict) for p in rows):
        return None
    dates = [str(p.get("mergedAt") or "") for p in rows
             if isinstance(p, dict) and p.get("mergedAt")
             and issue_of_pr(p.get("headRefName") or "", p.get("title") or "") == issue]
    return max(dates) if dates else ""


def branch_rung(row: dict, pr: dict | None, merged_at: str) -> int:
    """The highest rung taken on this PR's branch after a merge or branch reset."""
    history = row.get("history") or []
    branch = (pr or {}).get("headRefName") or ""
    resets = row.get("rung_reset") or {}
    reset_at = str(resets.get(branch) or "") if branch else ""
    if not history:
        if branch and branch in resets:
            return 0
        try:
            return int(row.get("rung", 0) or 0)
        except (TypeError, ValueError):
            return 0
    best = 0
    for entry in history:
        if not isinstance(entry, dict):
            continue
        # A row from before history carried a branch names no other branch, so
        # it belongs (unknown counts) rather than resetting the rung count.
        if pr is not None and "branch" in entry and entry.get("branch") != branch:
            continue
        at = str(entry.get("at") or "")
        if merged_at and not (at and at > merged_at):
            continue
        if reset_at and not (at and at > reset_at):
            continue
        try:
            best = max(best, int(entry.get("rung", 0) or 0))
        except (TypeError, ValueError):
            pass
    return best


# --- --refold: undo one SPLIT, on the PR the split closed ---------------------

REFOLD_LIVE_SUFFIX = "(written by cap-ladder.py --refold)"


def split_children(parent: str) -> list | None:
    """The parent's Linear children, or None when they cannot be read.

    The fixture seam is the ticket fixture's "children": [ids], with each child
    row in the same file. Only refold reads this; ticket() stays small.
    """
    fixture = os.environ.get("CAP_LADDER_LINEAR_FIXTURE")
    try:
        if fixture:
            rows = json.loads(Path(fixture).read_text()) or {}
            p = rows.get(parent)
            if p is None:
                return None
            ids = p.get("children") or []
            if not isinstance(ids, list):
                return None
            out = []
            for ident in ids:
                row = rows.get(ident)
                if row is None:
                    out.append({"identifier": ident, "state_type": "", "title": "",
                                "description": "", "comments": [], "unreadable": True})
                    continue
                comments = row.get("comments") or []
                if not isinstance(comments, list):
                    return None
                comments = sorted((c for c in comments if isinstance(c, dict)),
                                  key=lambda c: str(c.get("createdAt") or ""))
                out.append({"identifier": ident, "state_type": row.get("state_type") or "",
                            "title": row.get("title") or "", "description": row.get("description") or "",
                            "comments": comments})
            return out
        data = _sync().graphql(
            "query($id:String!){issue(id:$id){children(first:100){nodes{"
            "identifier title description state{type} "
            "comments(first:100){nodes{id body createdAt}}}}}}", {"id": parent})
        issue = data.get("issue")
        if issue is None:
            return None
        out = []
        for n in ((issue.get("children") or {}).get("nodes") or []):
            comments = (n.get("comments") or {}).get("nodes") or []
            comments = sorted((c for c in comments if isinstance(c, dict)),
                              key=lambda c: str(c.get("createdAt") or ""))
            out.append({"identifier": n.get("identifier") or "",
                        "state_type": (n.get("state") or {}).get("type", ""),
                        "title": n.get("title") or "", "description": n.get("description") or "",
                        "comments": comments})
        return out
    except Exception as exc:  # noqa: BLE001 - refold skips a parent it cannot read
        say(f"WARN could not read {parent}'s children ({str(exc)[:120]})")
        return None


def _linear_comments(issue: str) -> list | None:
    """One issue's comments, oldest first, or None when unreadable."""
    fixture = os.environ.get("CAP_LADDER_LINEAR_FIXTURE")
    try:
        if fixture:
            rows = json.loads(Path(fixture).read_text()) or {}
            row = rows.get(issue)
            if row is None:
                return None
            comments = row.get("comments") or []
            if not isinstance(comments, list):
                return None
        else:
            data = _sync().graphql(
                "query($id:String!){issue(id:$id){comments(first:100){nodes{"
                "id body createdAt}}}}", {"id": issue})
            node = data.get("issue")
            if node is None:
                return None
            comments = (node.get("comments") or {}).get("nodes") or []
        return sorted((c for c in comments if isinstance(c, dict)),
                      key=lambda c: str(c.get("createdAt") or ""))
    except Exception as exc:  # noqa: BLE001 - an unreadable thread is not an empty one
        say(f"WARN could not read {issue}'s comments ({str(exc)[:120]})")
        return None


def _refold_pr_view(slug: str, number: int) -> dict | None:
    rc, out = run(GH + ["pr", "view", str(number), "-R", slug, "--json",
                        "number,state,headRefName,headRefOid"])
    if rc != 0:
        return None
    try:
        data = json.loads(out or "{}")
    except ValueError:
        return None
    return data if isinstance(data, dict) and data else None


def _refold_pr_number(value) -> int | None:
    text = str(value or "").strip()
    m = re.search(r"/pull/(\d+)", text)
    if m:
        return int(m.group(1))
    return int(text) if text.isdigit() else None


def _refold_branch_head(slug: str, branch: str) -> tuple[bool, str]:
    """(exists, head). The same commits read reviewed_head_pr uses."""
    rc, out = run(GH + ["api", f"repos/{slug}/commits/{branch}", "--jq", ".sha"])
    head = out.strip() if rc == 0 else ""
    return (True, head) if head else (False, "")


def _refold_lane_ref(slug: str, child: str) -> str | None:
    """The child's branch on origin, "" when none, None when the read failed."""
    prefix = f"{LANE_PREFIX}{child.lower()}"
    rc, out = run(GH + ["api", f"repos/{slug}/git/matching-refs/heads/{prefix}", "--jq", ".[].ref"])
    if rc != 0:
        return None
    for line in out.splitlines():
        name = line.strip().removeprefix("refs/heads/")
        low = name.lower()
        if low == prefix or low.startswith(prefix + "-"):
            return name
    return ""


def _refold_open_prs(slug: str) -> list | None:
    rc, out = run(GH + ["pr", "list", "-R", slug, "--state", "open", "--limit", "200", "--json",
                        "number,headRefName,headRefOid,title,baseRefName,url,mergeable,isDraft,"
                        "statusCheckRollup,autoMergeRequest,body"])
    if rc != 0:
        return None
    try:
        rows = json.loads(out or "[]")
    except ValueError:
        return None
    return rows if isinstance(rows, list) else None


def _refold_child_started(child: dict, slug: str, prs: list | None) -> tuple[bool, str]:
    if child.get("unreadable"):
        return True, "its Linear row could not be read"
    state_type = child.get("state_type") or ""
    if state_type != "backlog":
        return True, f"state {state_type or 'unknown'}"
    branch = _refold_lane_ref(slug, child["identifier"])
    if branch is None:
        return True, "its branch could not be read"
    if branch:
        return True, f"branch {branch} is on origin"
    if prs is None:
        return True, "open PRs could not be read"
    for pr in prs:
        name = pr.get("headRefName") or ""
        title = pr.get("title") or ""
        if is_lane_branch(name, child["identifier"]) or re.search(
                rf"\b{re.escape(child['identifier'])}\b", title, re.I):
            return True, f"PR #{pr.get('number')} names it"
    return False, ""


def _refold_live_line(number: int, slug: str) -> str:
    return (f"Live: `gh pr view {number} -R {slug} --json state --jq .state` prints MERGED "
            f"{REFOLD_LIVE_SUFFIX}")


def _refold_new_description(description: str, live_line: str) -> tuple[str, bool]:
    """(description, changed). Append a Live line, replace a Live: none line, leave a real one.

    The usual spellings are "Live: none (why)" and "* Live: none": an optional
    list marker, Live:, and none as a word. A list-marked real check is left.
    """
    lines = (description or "").splitlines()
    live = re.compile(r"^\s*(?:[-*+]\s+)?Live:")
    none = re.compile(r"^\s*(?:[-*+]\s+)?Live:\s*none\b")
    for i, line in enumerate(lines):
        if live.match(line):
            if none.match(line):
                lines[i] = live_line
                return "\n".join(lines), True
            return description, False
    lines.append(live_line)
    return "\n".join(lines), True


def _refold_copy_body(child: dict, parent: str) -> tuple[str, str]:
    bodies = [str(c.get("body") or "") for c in (child.get("comments") or [])]
    digest = hashlib.sha256("\n".join(bodies).encode()).hexdigest()[:12]
    marker = f"<!-- refold:{child['identifier']}:{digest} -->"
    header = (f"Comments copied from {child['identifier']} "
              f"(folded back into {parent} by cap-ladder.py):")
    text = header + "\n\n" + ("\n".join(bodies) + "\n" if bodies else "") + marker
    return text, marker


def _refold_slug(parent: str, parent_ticket: dict | None, tgts: list) -> str:
    project = (parent_ticket or {}).get("project") or ""
    for target in tgts:
        if project and target.get("project") == project and target.get("slug"):
            return target["slug"]
    if len(tgts) == 1:
        return tgts[0].get("slug") or ""
    return ""


def _refold_filed_by_split(child: dict, parent: str) -> bool:
    """The child's description is the split's own filing line.

    Linear stores the script as a Markdown link: "by [cap-ladder.py](<...>)".
    The plain "by cap-ladder.py" spelling is the older form.
    """
    return bool(re.match(rf"^Split from {re.escape(parent)} by \[?cap-ladder\.py",
                         child.get("description") or ""))


def refold(issues: list, apply: bool) -> int:
    """Undo a SPLIT on each parent whose last decision is still SPLIT.

    Dry prints one line per action and writes nothing. Apply reopens the PR,
    returns the parent to Backlog, copies child comments, cancels unstarted
    children, writes the Live line and clears the branch's rung count. The first
    failure stops that parent with a RED line; its exit code is 1.
    """
    tgts = targets()
    state = read_state()
    red = False
    plan_parents = plan_fold = plan_left = 0
    for issue in issues:
        row = state.get(issue) or {}
        kind = (row.get("decision") or {}).get("kind")
        if kind != "SPLIT":
            say(f"{issue}: skipped: its last decision is {kind or 'none'}, not SPLIT; nothing changed")
            continue
        entry = next((e for e in reversed(row.get("history") or [])
                      if isinstance(e, dict) and e.get("pr") and e.get("branch")), None)
        number = _refold_pr_number((entry or {}).get("pr"))
        branch = str((entry or {}).get("branch") or "")
        if not entry or number is None:
            say(f"{issue}: skipped: no history entry names a PR and a branch; nothing changed")
            continue
        parent_ticket = ticket(issue)
        slug = _refold_slug(issue, parent_ticket, tgts)
        if not slug:
            say(f"{issue}: skipped: no dispatch target names its repo; nothing changed")
            continue
        pr = _refold_pr_view(slug, number)
        if not pr or pr.get("state") not in ("OPEN", "CLOSED"):
            say(f"{issue}: skipped: no closed PR #{number} was found in {slug}; nothing changed")
            continue
        if pr.get("headRefName") and str(pr.get("headRefName")).lower() != branch.lower():
            say(f"{issue}: skipped: PR #{number} is on {pr.get('headRefName')}, not {branch}; "
                "nothing changed")
            continue
        exists, _origin_head = _refold_branch_head(slug, branch)
        if not exists:
            say(f"{issue}: skipped: branch {branch} is not on origin; nothing changed")
            continue
        if parent_ticket is None:
            say(f"{issue}: skipped: its Linear ticket could not be read; nothing changed")
            continue
        children = split_children(issue)
        if children is None:
            say(f"{issue}: skipped: its Linear children could not be read; nothing changed")
            continue
        wanted = [c for c in children
                  if c.get("unreadable") or _refold_filed_by_split(c, issue)]
        not_filed = [(c, "not filed by the split") for c in children
                     if not c.get("unreadable") and not _refold_filed_by_split(c, issue)]
        prs = _refold_open_prs(slug) if any(
            not c.get("unreadable") and c.get("state_type") == "backlog" for c in wanted) else None
        statuses = [(c,) + _refold_child_started(c, slug, prs) for c in wanted]
        unstarted = [c for c, started, _why in statuses if not started]
        started = [(c, why) for c, is_started, why in statuses if is_started]
        left = started + not_filed
        head = str(pr.get("headRefOid") or entry.get("head") or "")
        live_line = _refold_live_line(number, slug)
        new_desc, live_changes = _refold_new_description(parent_ticket.get("description") or "", live_line)
        if apply:
            for child, why in left:
                say(f"leave {child['identifier']} ({why})")
        else:
            plan_parents += 1
            plan_fold += len(unstarted)
            plan_left += len(left)
            say(f"{issue}: reopen PR #{number} on {branch} at {head}")
            say(f"{issue}: write the finish row for PR #{number} on {branch} at {head}")
            say(f"{issue} to Backlog")
            for child in unstarted:
                say(f"copy {len(child.get('comments') or [])} comments of {child['identifier']}")
            for child, why in left:
                say(f"leave {child['identifier']} ({why})")
            for child in unstarted:
                say(f"cancel {child['identifier']} as folded back into {issue}")
            shown = next((line for line in new_desc.splitlines() if line.startswith("Live:")), live_line)
            say(f"{issue}: {'the Live line' if live_changes else 'leave the Live line'}: {shown}")
            say(f"clear the rung count for {branch}")
            continue

        if pr.get("state") != "OPEN":
            run(GH + ["pr", "reopen", str(number), "-R", slug])
        again = _refold_pr_view(slug, number)
        if not again or again.get("state") != "OPEN":
            state_seen = (again or {}).get("state") or "unreadable"
            say(f"RED: {issue}: PR #{number} did not reopen (state {state_seen}); "
                "parent and children left as they were")
            red = True
            continue
        # Rung 4's shape, durable before Backlog can let the worker pick: it finds
        # this PR on its own branch, not on sana/<id>.
        row["finish"] = {"pr": int(number), "branch": branch,
                         "head": str(again.get("headRefOid") or head),
                         "at": now().isoformat()}
        state[issue] = row
        write_state(state)
        if not lin("state", issue=issue, type="backlog"):
            say(f"RED: {issue}: PR #{number} is open, but Backlog failed; "
                "parent and children left as they were, and the PR stays open")
            red = True
            continue
        parent_comments = _linear_comments(issue)
        if parent_comments is None:
            say(f"RED: {issue}: its comments could not be read; no child comment was copied "
                "and no child was canceled")
            red = True
            continue
        markers = {line.strip() for c in parent_comments
                   for line in (c.get("body") or "").splitlines()
                   if line.strip().startswith("<!-- refold:")}
        failed = False
        for child in unstarted:
            body, marker = _refold_copy_body(child, issue)
            if marker in markers:
                continue
            rc, _ = run(SYNC + ["progress", issue, body, "--agent", "sana"])
            if rc != 0:
                say(f"RED: {issue}: could not copy {child['identifier']}'s comments to {issue}; "
                    f"{child['identifier']} was not canceled and the rest of this parent was left as it was")
                red = failed = True
                break
            markers.add(marker)
        if failed:
            continue
        for child in unstarted:
            note = (f"Folded back into {issue} by cap-ladder.py: the split was undone, "
                    f"the work continues on PR #{number}.")
            rc, _ = run(SYNC + ["progress", child["identifier"], note, "--agent", "sana"])
            if rc != 0:
                say(f"RED: {issue}: could not comment on {child['identifier']}; it was not canceled "
                    "and the rest of this parent was left as it was")
                red = failed = True
                break
            if not lin("state", issue=child["identifier"], type="canceled"):
                say(f"RED: {issue}: could not cancel {child['identifier']} after its comment was posted; "
                    "the rest of this parent was left as it was")
                red = failed = True
                break
        if failed:
            continue
        if live_changes and not lin("describe", issue=issue, text=new_desc):
            say(f"RED: {issue}: could not write the Live line; the rest of this parent was left as it was")
            red = True
            continue
        row["rung_reset"] = dict(row.get("rung_reset") or {})
        row["rung_reset"][branch] = now().isoformat()
        row["rung"] = 0
        for key in ("decision", "pending_close", "pending_close_head", "held", "snapshot", "handled"):
            row.pop(key, None)
        state[issue] = row
        write_state(state)
        say(f"{issue}: folded {len(unstarted)} child(ren) back into PR #{number}; "
            f"rung count cleared for {branch}")
    if not apply:
        say(f"refold plan: {plan_parents} parents, {plan_fold} children folded back, {plan_left} left")
    return 1 if red else 0


def release_step0(issue: str, apply: bool, why: str) -> str:
    """Step 0 no longer stops a ticket whose only cap is step 0's own: release
    that capout, spend no rung (PR #893 round 2, finding 1: it escalated to a
    paid rung-1 RCA, a PR close/reopen and a false cap comment)."""
    if not apply:
        return f"[dry] {issue}: {why}; would release its step-0 capout, {NO_RUNG}"
    ledger(["clear-capout", issue])
    return f"{issue}: {why}; its step-0 capout is released, {NO_RUNG}, the worker takes it"


def rung_zero(issue: str, t: dict, apply: bool) -> dict | None:
    """Rung 0 (ASK-5802): before the first RCA is paid for, ask whether the
    ticket should exist. Founder 2026-11-26: "chekcing if the ticket should
    exist should be step 0"; an RCA on a ticket that asks to build an existing
    file studies the wrong question.

    A STOP IS A LABEL, NEVER A CANCEL (founder decision on ASK-5802,
    2026-11-27; rca-ask5802-five-rounds-step0-cancel-2026-11-27.md). Rung 0
    used to hand a CLOSE to apply_decision; five review rounds found a real
    ticket that the matcher canceled each time. Now it returns LABEL and
    climb() runs ticket_step0.label_stop(), the same writer the worker uses.
    None means go on to rung 1.

    {"kind": "HOLD"}: the label is on, so the label holds it and no rung is
    spent. Removing the label is the undo: ticket_step0.gate() then stands
    down (the step0_labelled flag) and rung 1 runs as for any cap.
    {"kind": "RELEASE"}: a capout step 0 wrote itself (before this rule) that
    step 0 no longer stops (PR #893 round 2, finding 1)."""
    if STEP0_LABEL in ((t or {}).get("labels") or []):
        return {"kind": "HOLD"}
    entry = read_ledger().get(issue) or {}
    res = step0().gate(issue, (t or {}).get("text") or (t or {}).get("title") or "",
                       LEDGER + [str(ATTEMPTS)], apply)
    say(res["line"])
    if res["decision"] != "stop":
        return {"kind": "RELEASE", "why": "step 0 no longer stops it"} if step0_capout(entry) else None
    return {"kind": "LABEL", "res": res, "cites": res["cites"]}


STEP0_LABEL = "step0:already-built"


_STEP0_MOD = None


def step0():
    """ticket_step0.py, the one should-exist decision the worker also runs."""
    global _STEP0_MOD
    if _STEP0_MOD is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("kipi_ticket_step0_ladder", str(HERE / "ticket_step0.py"))
        _STEP0_MOD = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_STEP0_MOD)
    return _STEP0_MOD


# ASK-7786: a review child is the only part of a ticket that may overlap another ticket.
READS_AT_ONCE = 3
READ_DISK_GB = float(os.environ.get("CAP_LADDER_READ_DISK_GB") or 5.7)
READ_LOAD = float(os.environ.get("CAP_LADDER_READ_LOAD") or 60.0)
ROOM = cmd("CAP_LADDER_ROOM", ["bash", str(HERE / "linear-lanes.sh"), "--capacity"])
FIRST_SLUGS = ("assafkip/chief",)
_SIDE_LOCAL = threading.local()


class SideBySide:
    """ASK-7786: one turn for everything except the review child.

    The condition's lock is the turn. An item holds it for all of its work,
    and gives it up only while its review child runs.
    """

    def __init__(self):
        self.turn = threading.Condition()
        self.items = {}          # item -> "moving" | "reading"
        self.pids = set()        # review children running now
        self.errors = []

    def run(self, items, one) -> None:
        self.turn.acquire()
        try:
            for item in items:
                if self.errors:
                    break
                while True:
                    if self.errors:
                        break
                    moving = any(state == "moving" for state in self.items.values())
                    reading = [i for i, state in self.items.items() if state == "reading"]
                    if not moving and (not reading or (len(reading) < READS_AT_ONCE and self.room())):
                        break
                    # ASK-7786: the room answer can change without a notify, so ask again.
                    self.turn.wait(timeout=30)
                if self.errors:
                    break
                self.items[item] = "moving"
                threading.Thread(target=self._run_one, args=(item, one), daemon=True).start()
            while self.items:
                self.turn.wait(timeout=30)
            if self.errors:
                raise self.errors[0]
        finally:
            self.turn.release()

    def _run_one(self, item, one) -> None:
        _SIDE_LOCAL.side = self
        _SIDE_LOCAL.item = item
        self.turn.acquire()
        try:
            one(item)
        except BaseException as exc:   # SystemExit too: run() must hear it
            self.errors.append(exc)
        finally:
            self.items.pop(item, None)
            self.turn.notify_all()
            self.turn.release()
            _SIDE_LOCAL.side = None
            _SIDE_LOCAL.item = None

    @contextlib.contextmanager
    def reading(self):
        """In an item thread: become "reading" and let the turn go until the child ends."""
        if getattr(_SIDE_LOCAL, "side", None) is not self:
            yield
            return
        item = getattr(_SIDE_LOCAL, "item", None)
        if item not in self.items:
            yield
            return
        self.items[item] = "reading"
        self.turn.notify_all()
        self.turn.release()
        try:
            yield
        finally:
            self.turn.acquire()
            if item in self.items:
                self.items[item] = "moving"
            self.turn.notify_all()

    def room(self) -> bool:
        try:
            load = os.getloadavg()[0]
            free_gb = shutil.disk_usage(HOME).free / 1e9
        except OSError:
            return False
        if load >= READ_LOAD or free_gb < READ_DISK_GB:
            return False
        pids = " ".join(str(pid) for pid in sorted(self.pids))
        reading = sorted(item for item, state in self.items.items() if state == "reading")
        env = dict(os.environ, KIPI_LANE_STARTED_PIDS=pids)
        try:
            p = subprocess.run(ROOM, capture_output=True, text=True, timeout=60, env=env,
                               stdin=subprocess.DEVNULL)
            n = int((p.stdout or "").strip())
        except (OSError, subprocess.SubprocessError, ValueError):
            return False
        if p.returncode != 0 or n < 1:
            return False
        say(f"side by side: a further ticket starts while {', '.join(reading)} are read; "
            f"load {load:.2f}, {free_gb:.1f} GB disk free, room for {n}")
        return True


def _ended(p: subprocess.Popen, timeout: int) -> int:
    try:
        return p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        return 124


def run_logged(argv: list, log: Path, env: dict, timeout: int = 2700) -> int:
    """rc of a long child, its output to a file. A FILE, NEVER A PIPE: the
    reviewer's watchdog sleep inherits stdout and held pr-owner.py's pipe open
    for up to 40 minutes after the review ended (pr-owner.py run_logged)."""
    side = getattr(_SIDE_LOCAL, "side", None)
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as fh:
            # Started and noted BEFORE the turn is let go: room() must count the memory of a
            # child that began a moment ago.
            # The mark: a review this run started asks for no further run at its cap (kick_cap_ladder).
            p = subprocess.Popen(argv, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 env=dict(env, KIPI_CAP_LADDER_RUN="1"))
            if side is None:
                return _ended(p, timeout)
            side.pids.add(p.pid)
            with side.reading():
                rc = _ended(p, timeout)
            side.pids.discard(p.pid)
            return rc
    except OSError:
        return 127


DELTA_TRIES = 3                       # failed delta-review runs before the PR takes its rung


def delta_died(row: dict, key: str) -> bool:
    """True when the delta review of `key` started and left no result: the ladder
    was killed mid-run (ASK-6247). Two shapes: the in-flight marker, or an entry
    in delta_reviewed with no rc (what the old code wrote before the run, so a
    stale hold written by it heals with no hand edit of the state file)."""
    if key in (row.get("delta_inflight") or {}):
        return True
    ent = (row.get("delta_reviewed") or {}).get(key)
    return isinstance(ent, dict) and "rc" not in ent


def hold_applies(row: dict, sigs: list) -> bool:
    """The handled memory counts unless a delta review died AND this cap set can still
    retry it. PR #1215 round 1: a dead key voided the hold for the issue forever
    once another cap joined the row, so it re-climbed (an RCA and a Linear comment)
    every run. Only an all-approvedmoved cap set reaches delta_review()."""
    if not (sigs and all(s.startswith("approvedmoved:") for s in sigs)):
        return True
    # PR #1215 round 2: only the keys THIS cap set names; a dead marker of another PR
    # is not retried by this rung, so it must not void this hold.
    mine = {x.split(":", 1)[1].split("@")[0] for x in sigs}
    return not any(delta_died(row, k) for k in mine)


def prune_died(row: dict, keep: str = "") -> None:
    """Drop died-step markers the delta rung will never retry (the cap set moved on).
    `keep` is the one key this run is about to retry."""
    infl = row.get("delta_inflight") or {}
    for k in [k for k in infl if k != keep]:
        infl.pop(k)
    if not infl:
        row.pop("delta_inflight", None)
    ents = row.get("delta_reviewed") or {}
    for k in [k for k in ents if k != keep and delta_died(row, k)]:
        ents.pop(k)


def mark_handled(state: dict, issue: str, row: dict, sigs: list, **fields) -> None:
    """The one writer of the handled-memory fields the ladder records.

    Every stamp of last_at goes through here: the rung and decision successes,
    the delta review, and the rung 1-3 retry returns. The rung 4+ retry returns
    do not stamp yet (PR #928 review, captured). PR #906 review: the three rung
    1-3 retry returns came after rca() and never stamped, so with StartInterval
    7200 a stuck ticket got twelve Fable RCA sessions and twelve permanent
    Linear RCA comments a day instead of one (ASK-5849).
    """
    row.update(last_at=now().isoformat(), handled=sigs, **fields)
    state[issue] = row


def handled_head_of(row: dict, pr: dict | None, slug: str) -> str:
    """The head the handled memory was written for; "" when nothing records one.

    A ROW FROM BEFORE handled_head (ASK-7814). Every row in state.json on 2026-12-22 at
    06:30Z was written before PR #1422 stored handled_head, so a new commit on any of
    them waited out the full hold. For such a row the head comes from what the row was
    written for, nearest first: the new-head round on this PR, the PR's own verdict
    record (the review the cap is about), then the head the last rung was taken on.
    """
    if row.get("handled_head"):
        return str(row["handled_head"])
    if not pr:
        return ""
    last = (row.get("history") or [{}])[-1]
    if last.get("round_pr") == pr.get("number") and last.get("round_head"):
        return str(last["round_head"])
    if slug:
        got = str(review_record(REVIEWS, slug, pr["number"]).get("head_sha") or "")
        if got:
            return got
    return str(last.get("head") or "")


def head_moved(row: dict, pr: dict | None, slug: str) -> bool:
    """True when the open PR is at another head than the one the handled memory was written
    for. No open PR, or no recorded head, is no move: the memory holds (ASK-5849, a stuck
    ticket re-run every 2 h paid for twelve RCAs a day)."""
    seen = handled_head_of(row, pr, slug)
    now_head = (pr or {}).get("headRefOid") or ""
    return bool(seen and now_head and seen != now_head)


def fleet_hold(issue: str, target: str, check: str, t: dict, pr: dict | None,
               slug: str, state: dict, sigs: list, apply: bool, report: list) -> str:
    """Rung 0: a fleet-wide refusal holds the ticket, never spends a rung."""
    row = state.get(issue)
    if row is None:
        row = {}
        state[issue] = row
    r = int(row.get("rung", 0))
    if not apply:
        return (f"[dry] {issue}: would hold BLOCKED-ON one {check} fleet ticket, "
                f"{NO_RUNG}")
    if not target:
        return f"{issue}: the {check} refusal is fleet-wide; its fleet ticket was not filed, {NO_RUNG}"
    d = {"kind": "BLOCKED-ON", "target": target, "target_kind": "ticket",
         "rca": "fleet-refusal"}
    out = apply_decision(issue, d, t, pr, slug, r, row, state=state)
    if "retries" in out:
        return out
    mark_handled(state, issue, row, sigs, rung=r,
                 decision={"kind": "BLOCKED-ON", "target": target, "target_kind": "ticket",
                           "fleet_check": check})
    return f"{issue}: rung 0 (fleet-refusal) {out}"


def delta_review(issue: str, sigs: list, pr: dict, slug: str, row: dict, state: dict,
                 apply: bool, tgts: list, report: list) -> str | None:
    """The approved-then-moved rung: ONE recorded delta review, then the cap.

    A reviewer exit code is not evidence. The verdict record must be at this
    head and name an approval or a refusal; otherwise the delta try stays
    unspent in delta_reviewed and the state's tries decide whether it repeats.
    """
    key = f"{slug}#{pr['number']}"
    died = delta_died(row, key)
    if key in (row.get("delta_reviewed") or {}) and not died:
        return None
    if not apply:
        return (f"[dry] {issue}: PR #{pr['number']} approved at the cap, then moved; would "
                f"{'retry the delta review that died' if died else 'review the delta once'}")
    if died:
        # A step that died is a failed try, counted, so a review that kills its
        # caller every time still ends after DELTA_TRIES. The state's try is counted
        # here too: enter() runs after the review, so a killed run never reached it and
        # the review repeated with no limit (test_cap_ladder_killed_step.py).
        mark = (row.get("delta_inflight") or {}).get(key) or (row.get("delta_reviewed") or {}).get(key) or {}
        enter([], row, "approved_then_moved", issue, pr, slug, "the last run died",
              head=str(mark.get("head") or ""))
        row.get("delta_reviewed", {}).pop(key, None)
        (row.get("delta_inflight") or {}).pop(key, None)
        fails = int((row.get("delta_failed") or {}).get(key, 0)) + 1
        row.setdefault("delta_failed", {})[key] = fails
        row.pop("delta_inflight", None)
        state[issue] = row
        write_state(state)
        if not cap_states.tries_left(row, "approved_then_moved", slug, pr):
            return (f"{issue}: the delta review used its tries at this head; the PR stays open, "
                    f"{NO_RUNG}")
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("CAP_LADDER_REVIEWER"):
        return f"{issue}: REFUSED under pytest: CAP_LADDER_REVIEWER not redirected (live reviewer)"
    path = next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")
    if not path:
        report.append({"issue": issue, "rung": row.get("rung", 0), "decision": "DELTA", "red": True,
                       "note": f"no checkout path for {slug}"})
        return f"{issue}: no checkout path for {slug}, so no delta review; the cap stays"
    late = late_lane(issue, int(row.get("rung", 0)), report, during="the delta-review check")
    if late:
        return late
    head = str(pr.get("headRefOid") or "")
    raise_one_round(slug, pr["number"])
    env = dict(os.environ, KIPI_FLEET_API_KEYS="0")   # reviews bill the plan (ASK-4857)
    # ASK-6247 / PR #1210: this used to stamp "handled" and spend the one shot HERE,
    # before the run. A caller's 165 s timeout killed the ladder mid-review and the
    # PR then waited on a hold for a review that never finished. Now only an
    # in-flight marker is written before the run (no hold, no spent shot); a run
    # that dies leaves the marker, and delta_died() reads it as a failed try.
    row.setdefault("delta_inflight", {})[key] = {"head": head, "at": now().isoformat()}
    state[issue] = row
    write_state(state)
    log = STATE.parent / "reviews" / f"{slug.replace('/', '_')}-pr-{pr['number']}-delta.log"
    rc = run_logged(REVIEWER + [str(pr["number"]), "--repo", path, "--issue", issue, "--post"], log, env)
    row["delta_inflight"].pop(key, None)
    got = review_record(REVIEWS, slug, pr["number"])
    verdict = got.get("verdict") if _approved_waits().approval_head(got) == head else ""
    recorded = verdict in APPROVES or verdict in REFUSAL_VERDICTS
    rec = {"head": head, "at": now().isoformat(), "rc": rc}
    if recorded:
        rec["verdict"] = verdict
        row.setdefault("delta_reviewed", {})[key] = rec
        if verdict in APPROVES:
            mark_handled(state, issue, row, sigs)
            armed = arm_if_approved(issue, pr, slug, path, log, rec, report)
            write_state(state)
        else:
            # A recorded refusal is the cap's own answer: the next run takes the
            # normal rung, not another delta review.
            state[issue] = row
            write_state(state)
            armed = "; the delta was refused, so not armed; the normal rung follows"
    else:
        # NO RECORD IS NO VERDICT. An rc 0 with no verdict at this head must
        # not spend the one-shot delta, arm auto-merge, or mark the PR handled.
        # pr-review-agent.sh exits 0 on every review it ran, approve or not, so
        # any other rc is a review that never ran (PR #913 round 1, finding 2:
        # rc 127 from a launchd PATH with no claude; round 2: its exit-1 paths).
        # The shot stays unspent and the state's tries decide whether it repeats.
        row.get("delta_reviewed", {}).pop(key, None)
        fails = int((row.get("delta_failed") or {}).get(key, 0)) + (1 if rc == 0 else 0)
        row.setdefault("delta_failed", {})[key] = fails
        state[issue] = row
        write_state(state)
        note = (f"delta review left no verdict record at {head[:10]} (rc {rc}); "
                "it is neither an approval nor a refusal")
        report.append({"issue": issue, "rung": row.get("rung", 0), "decision": "DELTA",
                       "red": True, "note": note})
        return (f"{issue}: PR #{pr['number']} approved at the cap, then moved; {note}; "
                "the rung count is unchanged")
    if rc != 0:
        report.append({"issue": issue, "rung": row.get("rung", 0), "decision": "DELTA", "red": True,
                       "note": f"delta review exited {rc}; log {log}"})
    return (f"{issue}: PR #{pr['number']} approved at the cap, then moved; one delta review ran "
            f"(rc {rc}, log {log}){armed}; the rung count is unchanged")


def arm_if_approved(issue: str, pr: dict, slug: str, path: str, log: Path, rec: dict, report: list) -> str:
    """Arm auto-merge when the delta review approved the CURRENT head (ASK-6802).

    The scar: consulting #822 and #823 sat CLEAN and approved from 2026-12-08 23:28Z
    to 2026-12-10, because this rung posted kipi/reviewer-approved and stopped.
    pr-owner.py, the armer of last resort, skips PRs under 48h, and #823 went
    CONFLICTING when #822 landed: a second move and a new cap. The verdict record
    is read back, not the reviewer's rc: pr-review-agent.sh exits 0 on REQUEST
    CHANGES too, and an approval of an older head must not arm the new one.
    """
    got = review_record(REVIEWS, slug, pr["number"])
    head = pr.get("headRefOid", "")
    if not _approved_waits().approved_at(got, head):
        rec["arm"] = "not approved on this head"
        return "; not approved on the current head, so not armed"
    if os.environ.get("CAP_LADDER_GH") and not os.environ.get("CAP_LADDER_ARM"):
        # A world with a fake gh and the real armer would arm a real PR from a test.
        rec["arm"] = "refused: CAP_LADDER_ARM not redirected"
        return "; REFUSED to arm: CAP_LADDER_GH is redirected but CAP_LADDER_ARM is not"
    rc, out = run(ARMER + [str(pr["number"]), path, str(log), slug, head], timeout=180)
    fields = ((out.splitlines() or [""])[-1].split("|", 2) + ["", ""])[:3]
    state, err = fields[0], fields[2]
    rec["arm"] = state or f"armer exited {rc}"
    rec["arm_tries"] = int(rec.get("arm_tries", 0)) + 1
    ARMED_THIS_RUN.add(f"{slug}#{pr['number']}")
    if state == "armed":
        return "; approved on the current head, auto-merge armed"
    left = DELTA_TRIES - rec["arm_tries"]
    after = (f"arm_retry_sweep() retries it at the next run ({left} left)" if left > 0
             else "no retry left; pr-owner.py arms it once the PR is 48h old")
    report.append({"issue": issue, "rung": 0, "decision": "ARM", "red": True,
                   "note": f"PR #{pr['number']} approved but not armed: {rec['arm']} {err}; {after}".strip()})
    return f"; approved but NOT armed ({rec['arm']}{': ' + err if err else ''}); {after}"


ARM_FINAL = ("armed", "not approved on this head")
ARMED_THIS_RUN: set = set()   # one arm attempt per PR per run: the sweep never re-asks what delta_review just asked


def arm_retry_sweep(state: dict, listed: list, tgts: list, apply: bool, report: list) -> list:
    """Retry an arm that did not take (PR #1087 round 1, major 1).

    An approval of the current head is no cap (review_sigs), so climb() never sees
    that PR again: without this sweep one gh refusal (#823 went CONFLICTING, a 502,
    a spec hold) left it approved and unarmed until pr-owner.py's 48h pass, which
    is the ASK-6802 scar again. Bounded by DELTA_TRIES arms per PR, and only while
    the PR is open on the head the delta review saw.
    """
    open_by_key = {f"{slug}#{pr['number']}": (slug, pr) for slug, pr in listed}
    lines = []
    for issue, row in sorted(state.items()):
        for key, rec in (row.get("delta_reviewed") or {}).items():
            if "arm" not in rec or rec["arm"] in ARM_FINAL or rec["arm"].startswith("refused"):
                continue
            if int(rec.get("arm_tries", 0)) >= DELTA_TRIES or key not in open_by_key or key in ARMED_THIS_RUN:
                continue
            slug, pr = open_by_key[key]
            if pr.get("headRefOid") != rec.get("head"):
                continue      # a new head is a new review's question, not this arm's
            if not apply:
                lines.append(f"[dry] {issue}: would retry the auto-merge arm on {key}")
                continue
            path = next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")
            log = STATE.parent / "reviews" / f"{slug.replace('/', '_')}-pr-{pr['number']}-delta.log"
            lines.append(f"{issue}: arm retry on {key}" + arm_if_approved(issue, pr, slug, path, log, rec, report))
    return lines


def review_successor(issue: str, slug: str, new_pr: str, tgts: list, report: list, r: int,
                     full: bool = False) -> str:
    """One review of a successor PR on a suffix lane branch; the line for the Linear note.

    PR #982 round 1, major 2: the worker never sees a sana/<id>-<suffix> PR, and
    pr-owner.py skips PRs under 48h, so without this the successor sat unreviewed.
    The checkout path is read BEFORE anything runs: a target with no path (the
    test world's default) never reaches the live reviewer.
    """
    num = (new_pr or "").rstrip("/").rsplit("/", 1)[-1]
    path = next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")
    if not num.isdigit() or not path:
        why = f"no PR number in {new_pr!r}" if not num.isdigit() else f"no checkout path for {slug}"
        report.append({"issue": issue, "rung": r, "decision": "REVIEW", "red": True, "note": why})
        return f"none ran ({why})"
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("CAP_LADDER_REVIEWER"):
        return "REFUSED under pytest: CAP_LADDER_REVIEWER not redirected (live reviewer)"
    log = STATE.parent / "reviews" / f"{slug.replace('/', '_')}-pr-{num}-successor.log"
    argv = REVIEWER + [num, "--repo", path, "--issue", issue, "--post"]
    if full:
        argv.append("--full")
    _SIDE_LOCAL.starts = getattr(_SIDE_LOCAL, "starts", 0) + 1     # per ticket: others run beside it
    rc = run_logged(argv, log,
                    dict(os.environ, KIPI_FLEET_API_KEYS="0", KIPI_ROUTE_SEAT="claude"))
    # reviews bill the plan (ASK-4857); the route seat is a tools seat.
    if rc != 0:
        report.append({"issue": issue, "rung": r, "decision": "REVIEW", "red": True,
                       "note": f"successor review exited {rc}; log {log}"})
    return f"ran (rc {rc}, log {log})"


# A SUCCESSOR AT AN UNCHANGED HEAD IS THE SAME REVIEW (ASK-7787). Records are keyed per
# PR number, commit statuses per sha. So the ladder's successor inherited the old status
# text and lost the verdict it described. Measured 2026-12-21: #1387 (successor of #1356
# at e9e6e3a8) had #1356's REQUEST CHANGES replaced by an empty verdict after a fresh
# primary review and a second seat refused at its cap, and #1385 kept #1345's "second
# seat gave no verdict" pending with no script acting on it. Of 40 successors in 14
# days, none merged at the predecessor's head. So the review state follows the sha.
# A record moves only when its head_sha IS the successor's head: an approval never
# reaches another sha. The reviewer stays the record's main writer; this writes a
# successor record only when it has none at this head, or has only a no-verdict
# demotion while the predecessor holds findings (findings beat no verdict).
REFUSAL_VERDICTS = ("REQUEST CHANGES", "BLOCK")
APPROVALS = ("APPROVE", "APPROVE WITH NITS")


def _record_at(path: Path, head: str) -> dict:
    """The usable record at path when it describes head, else {}."""
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) and d.get("usable") is True and d.get("head_sha") == head else {}


def _seat_answered(path: Path, head: str) -> bool:
    """Any verdict at head, usable or not: review-risk-lib.sh's kick never restarts such a seat.

    PR 1453 round 2 (the seat's major): this guard read only USABLE records while the kick reads
    any, so a seat that answered unusably was restored and re-gated every run, the record flipping
    APPROVE and demoted every 2h with starts never moving."""
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    return isinstance(d, dict) and d.get("head_sha") == head and bool(d.get("verdict"))


def _no_verdict_demotion(d: dict) -> bool:
    return bool(d) and not d.get("verdict") and d.get("verdict_from") == "second-seat"


def _carry_record(src: Path, dst: Path, head: str, old: int, new: int, findings_win: bool) -> dict:
    """Copy src to dst when src is at head and dst has nothing better there; the copy or {}."""
    got = _record_at(src, head)
    have = _record_at(dst, head)
    if not got or (have and not (findings_win and _no_verdict_demotion(have)
                                 and got.get("verdict") in REFUSAL_VERDICTS)):
        return {}
    # The successor's own seat must start on its own head. Copying the
    # predecessor's one-start mark would suppress it forever.
    copied = {k: v for k, v in got.items() if k != "carry_second_seat"}
    write_json(dst, dict(copied, pr=new, carried_from=old))
    return got


def _carry_stamp(slug: str, old: int, new: int, head: str) -> bool:
    src = SEAT_STAMPS / f"{slug}__pr-{old}.{head}"
    dst = SEAT_STAMPS / f"{slug}__pr-{new}.{head}"
    if not src.exists() or dst.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(src.read_text())
    return True


def _post_gate(slug: str, head: str, state: str, desc: str) -> bool:
    rc, _ = run(GH + ["api", "-X", "POST", f"repos/{slug}/statuses/{head}", "-f", f"state={state}",
                      "-f", "context=kipi/reviewer-approved", "-f", f"description={desc[:140]}"])
    return rc == 0


def _seat_for(primary_by: str) -> str:
    """The second seat's route, the same rule as risk_kick_second_seat in review-risk-lib.sh.

    Both engines walk the same chain, so a codex-engine run with no seat asks the primary's
    model again (#1385, 2026-12-21: primary and second seat were both kimi-k3.1, and
    review-tier.py rightly refused it as a second signal).
    """
    return "route" if primary_by.startswith(("claude", "opus", "anthropic")) else "claude"


def _seat_due(prim_rec: dict, sec_rec: dict, old: int) -> bool:
    """A carried held approval with no second-seat verdict from another model, seat not yet run."""
    if prim_rec.get("carried_from") != old or prim_rec.get("carry_second_seat"):
        return False
    held = _no_verdict_demotion(prim_rec) or (prim_rec.get("verdict") in APPROVALS
                                              and prim_rec.get("primary_verdict") in APPROVALS)
    other = bool(sec_rec.get("verdict")) and _different_model(
        prim_rec.get("reviewed_by"), sec_rec.get("reviewed_by"))
    return held and not other


def _extra_read_file(slug: str, n: int) -> Path:
    return STATE.parent / "reviews" / f"{slug.replace('/', '_')}-pr-{n}-extra-read.json"


def _extra_read_state(slug: str, n: int) -> dict:
    try:
        d = json.loads(_extra_read_file(slug, n).read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _extra_read_spent(rec: dict, slug: str, n: int) -> bool:
    return bool(rec.get("carry_second_seat")) or _extra_read_state(slug, n).get("spent") is True


def _second_seat_once(slug: str, new: int, head: str, prim: Path, issue: str, tgts: list) -> str:
    """#1385's shape: one approval held, the second seat refused at its cap, no verdict.

    The approval is restored at the same sha by the same reviewer (the demotion kept it in
    primary_verdict), the codex engine gets the ladder's one raise for this PR, and the seat
    runs once now on a different model's seat. risk_promote / risk_demote in that run write
    the outcome. It is spent before the start, so a killed ladder never reads twice. A reader
    that could not run (exit 9, the machine) hands it back, up to EXTRA_READ_UNRUN times.
    """
    d = _record_at(prim, head)
    if d.get("primary_verdict") not in APPROVALS:
        return ""
    path = next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")
    if not path:
        return f"no checkout path for {slug}; the second seat did not run"
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("CAP_LADDER_REVIEWER"):
        return "REFUSED under pytest: CAP_LADDER_REVIEWER not redirected (live reviewer)"
    k = _extra_read_state(slug, new).get("unrun", 0)
    seat = _seat_for(str(d.get("reviewed_by") or ""))
    restored = {k: v for k, v in d.items() if k not in ("verdict_from", "demoted_at")}
    restored.update(verdict=d["primary_verdict"], stated=d["primary_verdict"], derived=d["primary_verdict"],
                    review=d.get("primary_review") or d.get("review"), carry_second_seat=seat)
    write_json(prim, restored)
    _rounds_mod().write_raise(str(REVIEWS / "codex"), slug, str(new), now().isoformat(),
                              str(STATE.parent / "raises.jsonl"))
    state = _extra_read_file(slug, new)
    write_json(state, {"spent": True, "unrun": k})
    log = STATE.parent / "reviews" / f"{slug.replace('/', '_')}-pr-{new}-second-seat.log"
    argv = REVIEWER + [str(new), "--engine", "codex", "--repo", path, "--post"]
    if issue.startswith("ASK-"):
        argv += ["--issue", issue]
    rc = run_logged(argv, log, dict(os.environ, KIPI_FLEET_API_KEYS="0",
                                    KIPI_ROUTE_SEAT=seat, KIPI_REVIEW_SEAT=seat))
    second = _record_at(REVIEWS / "codex" / f"{slug.replace('/', '_')}__pr-{new}.verdict.json", head)
    if rc in (9, 127) and not second.get("verdict") and k + 1 < EXTRA_READ_UNRUN:
        write_json(state, {"spent": False, "unrun": k + 1})
        current = _record_at(prim, head)
        if current.get("carry_second_seat") and current.get("verdict") in APPROVALS:
            write_json(prim, d)
        return (f"second reader did not run: a condition of the machine (rc {rc}, log {log}); "
                "the next ladder run starts it again")
    return f"second seat ran once on its own raise, seat {seat} (rc {rc}, log {log})"


def carry_same_head(slug: str, old: int, new: int, head: str, issue: str, tgts: list) -> str:
    """Move the predecessor's review state to a successor at the same head; "" when nothing moved."""
    if not (old and new and head) or old == new:
        return ""
    key = slug.replace("/", "_")
    prim = REVIEWS / f"{key}__pr-{new}.verdict.json"
    got = _carry_record(REVIEWS / f"{key}__pr-{old}.verdict.json", prim, head, old, new, findings_win=True)
    sec = _carry_record(REVIEWS / "codex" / f"{key}__pr-{old}.verdict.json",
                        REVIEWS / "codex" / f"{key}__pr-{new}.verdict.json", head, old, new, findings_win=False)
    answered = (_record_at(REVIEWS / "codex" / f"{key}__pr-{new}.verdict.json", head).get("verdict") or "")
    stamp = _carry_stamp(slug, old, new, head) if answered else False
    # THE POST IS RETRIED UNTIL IT LANDS (PR #1396 round 1, major): the record is written
    # first, so a failed POST left a carried refusal no later run would post again.
    now_rec = _record_at(prim, head)
    v = now_rec.get("verdict") or ""
    post_due = now_rec.get("carried_from") == old and v in REFUSAL_VERDICTS and not now_rec.get("carried_gate_posted")
    sec_now = _record_at(REVIEWS / "codex" / f"{key}__pr-{new}.verdict.json", head)
    seat_due = not post_due and _seat_due(now_rec, sec_now, old)
    if not (got or sec or stamp or post_due or seat_due):
        return ""
    out = f"#{new} carries #{old}'s review state at {head[:10]}"
    if post_due:
        ok = _post_gate(slug, head, "failure", f"carried from #{old}: {v} at this head; "
                        "review-redrive.py sends it to rework from those findings")
        if ok:
            write_json(prim, dict(now_rec, carried_gate_posted=True))
        out += (f": {v}, gate failure posted; review-redrive.py (dispatch, 15 min) reworks it" if ok
                else f": {v}, gate failure NOT posted; this sweep retries it every run (cap-ladder.py, 2h)")
    elif seat_due:
        out += ": no second-seat verdict; " + _second_seat_once(slug, new, head, prim, issue, tgts)
    return out


_RESUMES = re.compile(r"Resumes #(\d+)\.")


def carry_sweep(listed: list, tgts: list, apply: bool) -> list:
    """Every open ladder successor, every run: catches one opened before this code shipped."""
    out = []
    for slug, pr in listed:
        body = pr.get("body") or ""
        m = _RESUMES.search(body)
        if not (body.startswith(LADDER_SUCCESSOR_TAG) and m and pr.get("headRefOid")):
            continue
        issue = issue_of_pr(pr.get("headRefName", ""), pr.get("title", ""))
        if not apply:
            key, head, old = slug.replace("/", "_"), pr["headRefOid"], m.group(1)
            got = _record_at(REVIEWS / f"{key}__pr-{old}.verdict.json", head)
            have = _record_at(REVIEWS / f"{key}__pr-{pr['number']}.verdict.json", head)
            if got and (not have or (_no_verdict_demotion(have) and got.get("verdict") in REFUSAL_VERDICTS)):
                out.append(f"[dry] {issue}: would carry #{old}'s record ({got.get('verdict')!r}) to "
                           f"#{pr['number']} at {head[:10]}")
            continue
        line = carry_same_head(slug, int(m.group(1)), int(pr["number"]), pr["headRefOid"], issue, tgts)
        if line:
            out.append(f"{issue}: {line}")
    return out


def _seat_stamp(slug: str, n: int, head: str) -> dict:
    """The risk seat's stamp {pid, starts} for this PR and head (review-risk-lib.sh writes it), or {}."""
    try:
        d = json.loads((SEAT_STAMPS / f"{slug}__pr-{n}.{head}").read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _seat_alive(pid) -> bool:
    """Same rule as the lib: a pid is the seat only while ps shows it running pr-review-agent.sh."""
    if type(pid) is not int or pid <= 0:
        return False
    rc, out = run(["ps", "-o", "command=", "-p", str(pid)])
    return rc == 0 and "pr-review-agent.sh" in (out or "")


def _gate_state(pr: dict) -> str:
    for c in pr.get("statusCheckRollup") or []:
        if (c.get("context") or c.get("name")) == "kipi/reviewer-approved":
            return (c.get("state") or c.get("conclusion") or "").upper()
    return ""


def _review_tier_mod():
    import importlib.util
    spec = importlib.util.spec_from_file_location("review_tier_sweep", str(HERE / "review-tier.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _different_model(a, b) -> bool:
    """review-tier.py's one model comparison. No second opinion on an import fault."""
    try:
        return bool(_review_tier_mod().different_model(a, b))
    except Exception:
        return False


def _high_risk(slug: str, n: int) -> bool:
    """review-tier.py's own classes on the PR's files; a failed read is not HIGH (nothing runs)."""
    rc, out = run(GH + ["pr", "diff", str(n), "-R", slug, "--name-only"])
    if rc != 0 or not (out or "").strip():
        return False
    return bool(_review_tier_mod().risk_classes([x for x in out.splitlines() if x.strip()]))


SEAT_MAX_STARTS = 2   # review-risk-lib.sh MAX_STARTS: the two-start rule this sweep is bounded by
EXTRA_READ_UNRUN = 12  # a day of two-hourly runs, as cap-states.json's waits_for_rework


def _usable_other_model(prim_rec: dict, head: str, slug: str, n) -> bool:
    """A usable record at this head names a model different from the primary's."""
    for directory in (REVIEWS, REVIEWS / "codex"):
        other = _record_at(directory / f"{slug.replace('/', '_')}__pr-{n}.verdict.json", head)
        if other and _different_model(prim_rec.get("reviewed_by"), other.get("reviewed_by")):
            return True
    return False


def _both_approved(prim_rec: dict, head: str, slug: str, n) -> bool:
    """A no-verdict demotion stands between two real approvals of this head by two models.

    PR 1861, 2026-12-28: a start by hand was refused at the cap and took the approval back
    while the script's own second reader was still reading; it approved, and nothing restored.
    """
    other = _record_at(REVIEWS / "codex" / f"{slug.replace('/', '_')}__pr-{n}.verdict.json", head)
    return (_no_verdict_demotion(prim_rec) and prim_rec.get("primary_verdict") in APPROVALS
            and other.get("verdict") in APPROVALS
            and _different_model(prim_rec.get("reviewed_by"), other.get("reviewed_by")))


def _no_read_left(prim_rec: dict, head: str, slug: str, n) -> bool:
    """An approval taken back for want of a second verdict, and no reader will come any more.

    THE END OF A HELD HEAD IS A CAP (ASK-3829). The status said "cap-ladder.py takes this PR", but
    the rungs take only a cap and this was none: on 2026-12-29 such a PR stood still for good.
    Either the seat answered here without a second signal (its own model, or unusable), or both
    its starts and the PR's extra reads are spent.
    """
    if not (_no_verdict_demotion(prim_rec) and prim_rec.get("primary_verdict") in APPROVALS):
        return False
    if _seat_answered(REVIEWS / "codex" / f"{slug.replace('/', '_')}__pr-{n}.verdict.json", head):
        return not _both_approved(prim_rec, head, slug, n)
    return (_seat_stamp(slug, int(n), head).get("starts") or 0) >= SEAT_MAX_STARTS and _extra_read_spent(prim_rec, slug, n)


def risk_sweep(listed: list, tgts: list, apply: bool, state: dict | None = None,
               report: list | None = None) -> list:
    """Every open fleet PR whose gate is held at its head while its second seat is dead or refused.

    THE CONSUMER OF A HELD HEAD (ASK-7787). The risk hold's only other evaluator was a run of the
    reviewer at that head, and none was scheduled: PR 1428 (seat REQUEST CHANGES under a later
    primary APPROVE at 2616012f) read "waits on GitHub" every run, PR 1427 (seat refused at its cap,
    approval demoted at 1b494733) cost a rung, and PR 1416 merged only because a lane ran the
    reviewer by hand. So every run, for each such head, this runs the reviewer ONCE with
    --gate-only: no model call, it posts the head's recorded approval through the one status
    writer, whose risk hold restarts a dead seat (the lib's two-start rule) or makes a seat's
    refusal stand. A no-verdict demotion is restored first, the way _second_seat_once does, while
    the seat has a start left. After two dead starts, another model reads; a machine-only failure
    is retried up to EXTRA_READ_UNRUN, then review_sigs caps it. Keyed on the gate: gh's rollup
    carries no description, so the "risk hold" text is not readable here.
    """
    out = []
    for slug, pr in listed:
        head = pr.get("headRefOid") or ""
        n = pr.get("number")
        # The hold posts PENDING over an approval; success is done, failure is a finding.
        if not (head and n) or _gate_state(pr) != "PENDING":
            continue
        key = slug.replace("/", "_")
        prim = REVIEWS / f"{key}__pr-{n}.verdict.json"
        d = _record_at(prim, head)
        if not d:
            continue
        held = d.get("verdict") in APPROVALS
        demoted = _no_verdict_demotion(d) and d.get("primary_verdict") in APPROVALS
        if not (held or demoted):
            continue
        st = _seat_stamp(slug, int(n), head)
        # No stamp and no demotion: only a HIGH change has a seat to be absent. A NORMAL approval
        # waiting on CI is not this sweep's (review-redrive.py and the reviewer own it). The
        # rollup's own "risk hold" text is the direct evidence when GitHub carries it.
        risk_held = bool(_approved_waits().risk_held(pr.get("statusCheckRollup")))
        if not st and not demoted and not risk_held and not _high_risk(slug, int(n)):
            continue
        starts = st.get("starts") if type(st.get("starts")) is int else (SEAT_MAX_STARTS if st else 0)
        issue = issue_of_pr(pr.get("headRefName", ""), pr.get("title", "")) or f"PR #{n}"
        seat = _seat_for(str(d.get("reviewed_by") or ""))
        if state is not None and report is not None and not _usable_other_model(d, head, slug, n):
            row = state.get(issue) or {}
            enter(report, row, "second_seat_due", issue, pr, slug,
                  f"the second seat ({seat}) is started or waited for at {head[:10]}", wait=True)
            state[issue] = row
        if _seat_alive(st.get("pid")):
            out.append(f"{issue}: PR #{n} held at {head[:10]}: second seat pid {st.get('pid')} still running; "
                       "its verdict decides, this sweep looks again next run")
            continue
        both = _both_approved(d, head, slug, n)
        if demoted and not both and _seat_answered(REVIEWS / "codex" / f"{key}__pr-{n}.verdict.json", head):
            continue          # the seat answered here: no restore (the kick's own rule, see _seat_answered)
        if demoted and not both and starts >= SEAT_MAX_STARTS:
            if _extra_read_spent(d, slug, n):
                continue          # review_sigs calls it capped: the ladder's rungs own it
            if not apply:
                out.append(f"[dry] {issue}: PR #{n} held at {head[:10]}: one extra second read by the "
                           f"{seat} seat would run; an unrun read is handed back, up to {EXTRA_READ_UNRUN} starts")
                continue
            line = f"{issue}: PR #{n} held at {head[:10]}: " + _second_seat_once(slug, n, head, prim, issue, tgts)
            second = _record_at(REVIEWS / "codex" / f"{key}__pr-{n}.verdict.json", head)
            current = _record_at(prim, head)
            if (not second.get("verdict") and current.get("carry_second_seat")
                    and current.get("verdict") in APPROVALS):
                # Keep the reviewer's refusal or second-seat approval; only a still-restored approval demotes.
                write_json(prim, dict(d, carry_second_seat=current["carry_second_seat"]))
                line += "; the extra read died too: climb() takes the PR as a review cap at the next run"
            out.append(line)
            continue
        path = next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")
        what = ("restore the held approval and re-run the gate" if demoted else "re-run the gate")
        if not apply:
            out.append(f"[dry] {issue}: PR #{n} held at {head[:10]}, seat start {starts} of "
                       f"{SEAT_MAX_STARTS} and not running: would "
                       + (f"{what}, two models approved this head " if both else f"start the {seat} seat and {what} ")
                       + "(--gate-only, no model call)")
            continue
        if not path:
            out.append(f"{issue}: PR #{n} held at {head[:10]}: no checkout path for {slug}; not re-run")
            continue
        if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("CAP_LADDER_REVIEWER"):
            out.append("REFUSED under pytest: CAP_LADDER_REVIEWER not redirected (live reviewer)")
            continue
        if demoted:
            restored = {k: v for k, v in d.items() if k not in ("verdict_from", "demoted_at")}
            restored.update(verdict=d["primary_verdict"], stated=d["primary_verdict"],
                            derived=d["primary_verdict"], review=d.get("primary_review") or d.get("review"),
                            risk_restored_at=now().isoformat())
            write_json(prim, restored)
        log = STATE.parent / "reviews" / f"{key}-pr-{n}-gate-only.log"
        argv = REVIEWER + [str(n), "--repo", path, "--post", "--gate-only"]
        if issue.startswith("ASK-"):
            argv += ["--issue", issue]
        rc = run_logged(argv, log, dict(os.environ, KIPI_FLEET_API_KEYS="0"))
        out.append(f"{issue}: PR #{n} held at {head[:10]}, seat {seat} start {starts} of {SEAT_MAX_STARTS} and not "
                   f"running: {what} ran (rc {rc}, log {log}); the seat's verdict or the two-start rule "
                   "ends the hold")
    return out


def gate_note(slug: str, pr: dict | None) -> str:
    """The gating record's verdict and who set it, for the climb's log line (ASK-7787 Live)."""
    if not pr:
        return ""
    d = review_record(REVIEWS, slug, pr["number"])
    if not d:
        return "; gating record: none"
    return (f"; gating record at {str(d.get('head_sha') or '')[:10]}: verdict {d.get('verdict')!r}"
            f" verdict_from {d.get('verdict_from') or 'primary'}")


def _raised_since(slug: str, number: int, at: str) -> bool:
    """True when the ladder's own raises.jsonl holds a raise for this PR written at or after `at`."""
    try:
        lines = (STATE.parent / "raises.jsonl").read_text().splitlines()
    except OSError:
        return False
    for raw in lines:
        try:
            r = json.loads(raw)
        except ValueError:
            continue
        if (isinstance(r, dict) and r.get("slug") == slug and str(r.get("pr")) == str(number)
                and str(r.get("at") or "") >= at):
            return True
    return False


# A RUNG BUYS ONE REVIEW OF THE NEXT HEAD (ASK-7787). With no successor
# PR, the commit a rung asked for lands on the kept PR (its raise was written at the rung)
# or, when the PR was closed first (the worker's WIP release), on a PR the worker opens at
# the new head. That PR inherits the work's round count (ASK-6627) and is capped on arrival
# with no raise. One raise per PR per rung, verified against raises.jsonl, never at a head
# a closed PR on the branch already had.
def new_head_round(issue: str, pr: dict | None, slug: str, row: dict, last: dict, apply: bool,
                   tgts: list, report: list, state: dict, sigs: list) -> str:
    if not pr or not last.get("rung") or not last.get("at"):
        return ""
    head = pr.get("headRefOid") or ""
    if not head or last.get("head") == head:
        return ""
    if last.get("branch") and pr.get("headRefName") != last["branch"]:
        return ""
    n = int(pr["number"])
    if last.get("pr") == n:
        return ""        # the rung's own round went to this kept PR already
    if str(last.get("new_pr") or "").rstrip("/").endswith(f"/pull/{n}"):
        # A successor opened before this change got its raise at open, and the
        # reviewer spent it on the old head (#1399 at b03d9d5b after rung 3): its
        # record is AT the head the rung was taken on. That round reviewed no new
        # work, so the first new head gets the round the rung meant to buy.
        if str(review_record(REVIEWS, slug, n).get("head_sha") or "") != str(last.get("head") or "-"):
            return ""
    key = f"{slug}#{n}@rung{last['rung']}"
    if key in (row.get("new_head_rounds") or []) or _raised_since(slug, n, str(last["at"])):
        return ""
    seen = reviewed_head_pr(slug, pr.get("headRefName") or "")
    if seen is None or seen:
        return ""        # a gh fault, or a head a closed PR already had: no round for it
    if not apply:
        return f"[dry] {issue}: PR #{n} is new work at {head[:10]} after rung {last['rung']}: would give it one ladder round"
    raise_one_round(slug, n)
    last.update(round_pr=n, round_head=head)       # a cap at this head waits for rework
    mark_handled(state, issue, row, sigs, handled_head=head,
                 new_head_rounds=(row.get("new_head_rounds") or [])[-20:] + [key])
    reviewed = review_successor(issue, slug, f"https://github.com/{slug}/pull/{n}", tgts, report, int(last["rung"]))
    return (f"{issue}: PR #{n} is new work at {head[:10]} after rung {last['rung']}: one ladder round, "
            f"review {reviewed}; {NO_RUNG}")


def _dispute_file(slug: str, pr_number) -> Path:
    return REVIEWS / f"{_review_file_key(slug)}__pr-{pr_number}.dispute.json"


def _new_dispute_open(row: dict, slug: str, pr: dict | None) -> bool:
    """True when this head's dispute file is not settled in the row yet."""
    if not pr:
        return False
    head = str(pr.get("headRefOid") or "")
    path = _dispute_file(slug, pr.get("number"))
    if not head or not path.is_file():
        return False
    try:
        data = json.loads(path.read_text())
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or str(data.get("head") or "") != head:
        return False
    key = f"{head}:{checksum}"
    return key not in (row.get("disputes") or {})


def _save_dispute_row(state: dict | None, issue: str, row: dict) -> None:
    """Persist a settlement before a judge starts, without dropping this run's rows."""
    if state is None:
        return
    state[issue] = row
    write_state(state)


def _dispute_commands(claim: dict) -> str:
    test = " ".join(str(claim.get("test") or "").split())[:300]
    brk = claim.get("break") if isinstance(claim.get("break"), dict) else {}
    return (f"test `{test}`; break `{brk.get('file')}` anchor "
            f"`{brk.get('anchor')}` -> `{brk.get('replacement')}`")


def _dispute_flag_names(issue: str, head: str) -> list:
    """Every ledger flag of issue holding the worker on this head."""
    prefix = f"disputed_{str(head)[:12]}_"
    entry = read_ledger().get(issue)
    if not isinstance(entry, dict):
        return []
    return sorted(key for key in entry
                  if isinstance(key, str) and key.startswith(prefix))


def clear_dispute_flags(issue: str, head: str) -> None:
    """Release the worker hold after a settlement or a judge review."""
    for flag in _dispute_flag_names(issue, head):
        ledger(["clear-flag", issue, flag])


def _at_time(value):
    """A datetime for an ISO string or an epoch, or None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _last_move(slug, number, issue, state, runs):
    """Combine one PR's records without borrowing another issue's history."""
    stamps = []
    for directory in (REVIEWS, REVIEWS / "codex"):
        try:
            record = json.loads((directory / f"{slug.replace('/', '_')}__pr-{number}.verdict.json").read_text())
        except (OSError, ValueError):
            continue  # Only verdicts count. A refusal is not a move.
        if isinstance(record, dict):
            stamps.append(record.get("ts"))

    issue_row = state.get(issue) or {}
    for history in issue_row.get("history") or []:
        if not isinstance(history, dict):
            continue
        same_pr = str(history.get("pr")) == str(number)
        same_sig = any(str(sig).endswith(f"{slug}#{number}")
                       for sig in history.get("sigs") or [])
        if same_pr or same_sig:
            stamps.append(history.get("at"))
    for run_row in runs:
        same_pr = run_row.get("slug") == slug and str(run_row.get("pr")) == str(number)
        if same_pr and run_row.get("outcome", "ran") == "ran":
            stamps.append(run_row.get("at"))
    return max((move for move in map(_at_time, stamps) if move is not None), default=None)


def unmoved(hours: int = 24) -> tuple:
    """Find capped PRs stuck beyond the window so the watchdog can report them."""
    UNREAD_REPOS.clear()
    state = read_state()
    runs = []
    for line in RUNS.read_text().splitlines() if RUNS.exists() else []:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            runs.append(row)
    cutoff = now() - timedelta(hours=hours)
    rows = []
    for target in targets():
        slug = target["slug"]
        if _pr_owner().pause_file(target.get("path", ""), slug):
            continue                    # not started: its changes are ready, and nobody has to move them
        for pr in open_prs(slug):
            number, head, branch = pr["number"], pr.get("headRefOid"), pr.get("headRefName") or ""
            issue = issue_of_pr(branch, pr.get("title", ""))
            sigs = review_sigs(slug, number, REVIEWS, head, branch=branch, issue=issue)
            issue_row = state.get(issue) or {}
            if not sigs or issue_row.get("held"):
                continue
            last = _last_move(slug, number, issue, state, runs)
            if last is None or last < cutoff:
                rc, out = run(GH + [
                    "api", f"repos/{slug}/commits/{head}", "--jq", ".commit.committer.date"])
                pushed = _at_time(out) if rc == 0 else None
                if pushed is not None and (last is None or pushed > last):
                    last = pushed
                if last is None or last < cutoff:
                    rows.append((f"{slug}#{number}", "no recorded move" if last is None else
                                 f"{int((now() - last).total_seconds() // 3600)} hours"))
    return rows, set(UNREAD_REPOS)


def _review_file_for_row(reviews: Path, row: dict):
    """The review file a work-round row names, in either record dir."""
    review = str(row.get("review") or "")
    if not review:
        return None
    path = Path(review)
    candidates = [path] if path.is_absolute() else [reviews / path, reviews / path.name,
                                                   reviews / "codex" / path.name]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            pass
    return None


def _judge_landed(slug: str, pr_number, head: str, started, reviews: Path = REVIEWS,
                  epoch=None) -> bool:
    """True when a counted round for this PR and head is new enough.

    The round is read through review-rounds.py. Its time is the row's own
    `at` when it has one, else the review file's mtime against the judge start. The epoch is the real clock, because the
    ladder's CAP_LADDER_NOW is a test clock and file mtimes are not.
    """
    start = _at_time(started)
    if start is None or not head:
        return False
    try:
        rr = _rounds_mod()
        rows = rr._rows(str(reviews))
    except Exception:
        return False
    start_epoch = None
    try:
        if epoch is not None:
            start_epoch = float(epoch)
    except (TypeError, ValueError):
        start_epoch = None
    if start_epoch is None:
        start_epoch = start.timestamp()
    for row in rows:
        if not isinstance(row, dict) or "struck" in row:
            continue
        if row.get("slug") != slug or str(row.get("pr")) != str(pr_number):
            continue
        try:
            if not rr._same_head(row.get("head"), head):
                continue
        except Exception:
            continue
        path = _review_file_for_row(reviews, row)
        row_at = _at_time(row.get("at") or row.get("ts") or row.get("time")
                          or row.get("started_at"))
        if row_at is not None:
            if row_at < start:
                continue
        else:
            if path is None:
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime < start_epoch:
                continue
        review = str(path) if path is not None else str(row.get("review") or "")
        try:
            if rr.round_counts(str(reviews), slug, review):
                return True
        except Exception:
            continue
    return False


def _head_already_judged(row: dict, head: str) -> bool:
    """One landed judge per head: any entry's finished judge bars another."""
    disputes = row.get("disputes")
    if not isinstance(disputes, dict):
        return False
    return any(isinstance(e, dict) and e.get("head") == head
               and isinstance(e.get("judge"), dict)
               and bool(e["judge"].get("finished_at"))
               for e in disputes.values())


def _judge_required(entry: dict) -> bool:
    if isinstance(entry.get("judge"), dict):
        return True
    return any(isinstance(r, dict) and r.get("outcome") == "unsettled"
               for r in entry.get("results") or [])


def _judge_epoch(judge: dict):
    """Real-clock start for the mtime read; an old entry falls back to the state file."""
    if judge.get("started_epoch") is not None:
        return judge.get("started_epoch")
    try:
        return STATE.stat().st_mtime
    except OSError:
        return None


def _judge_entry(issue: str, pr: dict, slug: str, row: dict, apply: bool,
                 tgts: list, report: list, state: dict | None, head: str,
                 entry: dict, settled_line: str = "", evidence: bool = False) -> str:
    """Start or retry the one judge for an entry, and land it only on a round."""
    n = int(pr["number"])
    judge = entry.get("judge") if isinstance(entry.get("judge"), dict) else {}
    tries = int(entry.get("judge_tries", 0) or 0)
    started_tries = tries
    defer = bool(row.get("_defer_enter"))

    def record(note: str, own_used: int, red: bool, wait: bool) -> None:
        if defer:
            row["_judge_pending"] = {"note": note, "own_used": own_used,
                                     "red": red, "wait": wait}
        else:
            enter(report, row, "judge_due", issue, pr, slug, note, own_used=own_used,
                  red=red, decision="JUDGE", wait=wait)

    started = str(judge.get("at") or "")
    if started and _judge_landed(slug, n, head, started, epoch=_judge_epoch(judge)):
        if apply:
            judge = dict(judge)
            judge.setdefault("finished_at", now().isoformat())
            entry["judge"] = judge
            _save_dispute_row(state, issue, row)
            clear_dispute_flags(issue, head)
        return ""
    if _head_already_judged(row, head):
        if apply:
            clear_dispute_flags(issue, head)
        return ""
    if tries >= DELTA_TRIES:
        note = f"the judge did not land after {tries} tries"
        if apply:
            judge = dict(judge)
            judge["review"] = note
            entry["judge"] = judge
            _save_dispute_row(state, issue, row)
            record(note, started_tries, True, False)
        return ""
    if not apply:
        what = "the evidence-only dispute" if evidence else "the unsettled claim"
        record(what, started_tries, False, True)
        return (f"[dry] {issue}: PR #{n} at {head[:10]}: {what} has not landed; "
                f"would retry the Opus judge, {NO_RUNG}")
    started = now().isoformat()
    entry["judge"] = {"at": started, "started_epoch": time.time(), "review": "started"}
    tries += 1
    entry["judge_tries"] = tries
    if not entry.get("raised"):
        entry["raised"] = True
        entry["raise_at"] = started
        _save_dispute_row(state, issue, row)
        try:
            raise_one_round(slug, n)
        except Exception:
            entry.pop("raised", None)
            entry.pop("raise_at", None)
            _save_dispute_row(state, issue, row)
            raise
    else:
        _save_dispute_row(state, issue, row)
    judged = review_successor(issue, slug, f"https://github.com/{slug}/pull/{n}",
                              tgts, report, int(row.get("rung", 0) or 0), full=True)
    if _judge_landed(slug, n, head, started, epoch=entry["judge"]["started_epoch"]):
        entry["judge"]["review"] = judged
        entry["judge"]["finished_at"] = now().isoformat()
        _save_dispute_row(state, issue, row)
        clear_dispute_flags(issue, head)
        record("the dispute judge landed", started_tries, False, False)
        if evidence:
            return (f"{issue}: PR #{n} at {head[:10]}: the evidence-only dispute was judged once "
                    f"by Opus with tools: {judged}; {NO_RUNG}")
        return f"{settled_line}; Opus with tools judges the unsettled claim once: {judged}"
    note = (f"judge did not land: no counted round at {head[:10]} "
            f"at or after {started}")
    entry["judge"]["review"] = f"{judged}; {note}"
    if tries >= DELTA_TRIES:
        note = f"the judge did not land after {tries} tries"
        entry["judge"]["review"] = f"{judged}; {note}"
        _save_dispute_row(state, issue, row)
        record(note, started_tries, True, False)
        return ""
    _save_dispute_row(state, issue, row)
    record(note, started_tries, True, False)
    if evidence:
        return (f"{issue}: PR #{n} at {head[:10]}: the evidence-only dispute {note}: {judged}; "
                f"the flag stays, the next run retries the judge; {NO_RUNG}")
    return (f"{settled_line}; {note}: {judged}; the flag stays, the next run retries the judge; "
            f"{NO_RUNG}")


def _judge_flag_only(issue: str, pr: dict, slug: str, row: dict, apply: bool,
                     tgts: list, report: list, state: dict | None, head: str) -> str:
    """A dispute recorded with evidence and no claim file is judged once."""
    n = int(pr["number"])
    flags = _dispute_flag_names(issue, head)
    if not flags:
        # The worker's flag can be gone while the judge is still not landed.
        disputes = row.get("disputes")
        if isinstance(disputes, dict):
            for entry in disputes.values():
                if (isinstance(entry, dict) and entry.get("head") == head
                        and entry.get("flag") and _judge_required(entry)):
                    return _judge_entry(issue, pr, slug, row, apply, tgts, report, state,
                                        head, entry, evidence=True)
        return ""
    flag = flags[0]
    key = f"{head}:{flag}"
    disputes = row.get("disputes")
    if not isinstance(disputes, dict):
        disputes = {}
    if key in disputes:
        entry = disputes[key]
        if _judge_required(entry):
            return _judge_entry(issue, pr, slug, row, apply, tgts, report, state, head,
                                entry, evidence=True)
        if apply:
            clear_dispute_flags(issue, head)
        return ""
    if not apply:
        return (f"[dry] {issue}: PR #{n} at {head[:10]} has an evidence-only dispute; "
                f"would have Opus with tools judge it once, {NO_RUNG}")
    entry = {"head": head, "flag": flag, "at": now().isoformat(),
             "results": [{"finding": 1, "outcome": "unsettled",
                          "why": "no dispute file for this head; the evidence is judged once"}]}
    disputes = dict(disputes)
    disputes[key] = entry
    row["disputes"] = disputes
    return _judge_entry(issue, pr, slug, row, apply, tgts, report, state, head,
                        entry, evidence=True)


def settle_dispute(issue: str, pr: dict | None, slug: str, row: dict, apply: bool,
                   tgts: list, report: list, state: dict | None = None) -> str:
    """Settle this PR head's dispute claim before any rung, at most once per file.

    Returns a line for the caller and an empty string when there is nothing to
    settle. A false claim whose round is given back sets row[_dispute_fresh] so
    the caller can let new_head_round() start the one fresh tools-seat review.
    """
    if not pr or not slug:
        return ""
    n = int(pr["number"])
    head = str(pr.get("headRefOid") or "")
    if not head:
        return ""
    path = _dispute_file(slug, n)
    data = None
    if path.is_file():
        try:
            candidate = json.loads(path.read_text())
        except (OSError, ValueError):
            say(f"{issue}: PR #{n}: the dispute file could not be read; it was ignored")
            candidate = None
        if not isinstance(candidate, dict):
            say(f"{issue}: PR #{n}: the dispute file is not an object; it was ignored")
        else:
            file_head = str(candidate.get("head") or "")
            if file_head == head:
                data = candidate
            else:
                say(f"{issue}: PR #{n}: the dispute is for head {file_head[:10] or 'unknown'}, "
                    f"not the current {head[:10]}; it was refused")
    if data is None:
        return _judge_flag_only(issue, pr, slug, row, apply, tgts, report, state, head)
    claims = data.get("claims")
    if not isinstance(claims, list):
        claims = []
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    key = f"{head}:{checksum}"
    disputes = row.get("disputes")
    if not isinstance(disputes, dict):
        disputes = {}
    if key in disputes:
        entry = disputes[key]
        if _judge_required(entry):
            summary = ", ".join(f"finding {r.get('finding')}: {r.get('outcome')}"
                                for r in entry.get("results") or [])
            line = f"{issue}: PR #{n} at {head[:10]}: dispute settled ({summary}); {NO_RUNG}"
            return _judge_entry(issue, pr, slug, row, apply, tgts, report, state, head,
                                entry, settled_line=line)
        if apply:
            clear_dispute_flags(issue, head)
        return ""
    if not apply:
        return (f"[dry] {issue}: PR #{n} at {head[:10]} has {len(claims)} disputed "
                f"finding(s); would settle them with review_dispute.py, {NO_RUNG}")
    disputes = dict(disputes)
    row["disputes"] = disputes
    rc, out = run(REVIEW_DISPUTE + ["settle", "--repo", _target_path(slug, tgts),
                                   "--reviews", str(REVIEWS), "--claim", str(path)],
                  timeout=650 * max(1, len(claims)) + 150)
    results = []
    parsed = None
    for line in reversed((out or "").splitlines()):
        try:
            parsed = json.loads(line)
            break
        except ValueError:
            continue
    if isinstance(parsed, dict) and isinstance(parsed.get("results"), list):
        results = [r for r in parsed["results"] if isinstance(r, dict)]
    if len(results) < len(claims):
        results += [{"outcome": "unsettled", "why": f"the settler exited {rc}"}
                    for _ in range(len(claims) - len(results))]
    entry = {"head": head, "checksum": checksum, "at": now().isoformat(),
             "results": [{"finding": i + 1, "outcome": r.get("outcome") or "unsettled",
                          "why": r.get("why") or ""}
                         for i, r in enumerate(results[:len(claims)])]}
    disputes[key] = entry
    _save_dispute_row(state, issue, row)

    lines = [f"**Dispute settlement for PR #{n} at {head[:10]}.**"]
    for i, claim in enumerate(claims):
        result = entry["results"][i] if i < len(entry["results"]) else {
            "outcome": "unsettled", "why": "no result"}
        lines.append(f"- finding {i + 1}: {result['outcome']}; {result['why']}. "
                     f"Commands: {_dispute_commands(claim if isinstance(claim, dict) else {})}")
    rc_sync, _ = run(SYNC + ["progress", issue, "\n".join(lines), "--agent", "sana"])
    if rc_sync != 0:
        report.append({"issue": issue, "rung": row.get("rung", 0),
                       "decision": "DISPUTE", "red": True,
                       "note": "the dispute settlement could not be posted on the issue"})
    summary = ", ".join(f"finding {r['finding']}: {r['outcome']}" for r in entry["results"])
    line = f"{issue}: PR #{n} at {head[:10]}: dispute settled ({summary}); {NO_RUNG}"

    outcomes = [r.get("outcome") for r in entry["results"]]
    if "false" in outcomes:
        review = str(data.get("review") or "")
        open_left = ["unknown"]
        if review:
            try:
                open_left = _rounds_mod().open_blocking(str(REVIEWS), slug, review)
            except Exception:
                open_left = ["unknown"]
        if not open_left:
            entry["round_given_back"] = True
            _save_dispute_row(state, issue, row)
            if "unsettled" not in outcomes:
                clear_dispute_flags(issue, head)
            row["_dispute_fresh"] = True
            return line + "; the round was given back, so one fresh review of this head follows"
    if "unsettled" in outcomes:
        if _head_already_judged(row, head):
            if apply:
                clear_dispute_flags(issue, head)
            return (f"{line}; Opus already judged this head and the finding stays; "
                    f"the next run goes on to the rung, {NO_RUNG}")
        return _judge_entry(issue, pr, slug, row, apply, tgts, report, state, head,
                            entry, settled_line=line)
    clear_dispute_flags(issue, head)
    return line


def _target_path(slug: str, tgts: list) -> str:
    return next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")


# NO STEP ON A COMMIT NOBODY READ (ASK-7786). The cap counts rounds, not commits. On
# 2026-12-23 PRs 1535 and 1580 lost an Opus approval to a reviewer with no tools, fixed its
# finding, and stood capped at a head no reviewer had seen; PRs 1482 and 1489 were closed at
# one. So before a step the ladder buys ONE review of an unread head, in the same run.
# THE BOUND: a refused read is followed by the step it was bought for, so pushing again
# costs the PR a rung each time; and a branch gets UNREAD_READS landed reads in all, keyed
# by branch, so a new PR number brings no new ones. A review that does not land is a failed
# try; the DELTA_TRIES-th takes the step with no read, so an outage costs one rung and not
# the reads after it. The last read is kept for CLOSE_RUNG and above, where a step can close.
# THE CLOSE: an unread head there is spared ONCE per branch (routed to rescope, or left open
# when it moved during the decision). The next closing step is taken, read or not. With no
# limit here a branch with its reads used was rescoped for ever (PR #1613 round 2). An
# approved head shares that pass: a review cap never climbs there, but a worker cap does.
UNREAD_READS = 4                      # landed ladder reads per branch: rungs 1 to 3 and the closing rung


def _verdict_records(slug: str, number: str = "*") -> list:
    """Usable verdict records of both engines, each as its FIRST reviewer left it.

    A second seat that refuses rewrites the primary's record (verdict, review) and leaves
    reviewed_by alone, so the reviewer named there gave primary_verdict, not verdict.
    """
    out, had_tools = [], _rounds_mod().had_tools
    for d in (REVIEWS, REVIEWS / "codex"):
        for p in d.glob(f"{slug.replace('/', '_')}__pr-{number}.verdict.json"):
            try:
                rec = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if not isinstance(rec, dict) or rec.get("usable") is not True:
                continue
            if rec.get("verdict_from") == "second-seat":
                rec = dict(rec, verdict=rec.get("primary_verdict"), review=rec.get("primary_review"))
            if rec.get("verdict") and had_tools(rec) is not False and not _disproved(slug, rec):
                out.append(rec)
    return out


def head_read(slug: str, head: str) -> bool:
    """True when a reviewer with tools gave a verdict on this sha, under any PR number."""
    aw = _approved_waits()
    return any(aw.approval_head(r) == head for r in _verdict_records(slug))


def head_approved(slug: str, head: str) -> bool:
    """True when a reviewer with tools approved this sha, also when a second seat refused after it.

    head_read() and this read the same records: PR 1508 round 7, a demoted approval was a read
    to the one and a refusal to the other, and the closing rung skipped its pass.
    """
    aw = _approved_waits()
    return any(aw.approval_head(r) == head and r.get("verdict") in APPROVES for r in _verdict_records(slug))


def read_key(slug: str, pr: dict) -> str:
    """By branch: a new PR number on it brings no new reads and no new pass."""
    return f"{slug}:{pr.get('headRefName')}"


def spared(row: dict, slug: str, pr: dict) -> bool:
    """True when this branch used its one pass from a closing step."""
    return bool(((row.get("unread_reads") or {}).get(read_key(slug, pr)) or {}).get("spared"))


def spare(row: dict, slug: str, pr: dict) -> None:
    row.setdefault("unread_reads", {}).setdefault(read_key(slug, pr), {"landed": 0, "fails": 0})["spared"] = True


def live_head(slug: str, number: int) -> str:
    """The PR's head on GitHub now; "" on a gh fault."""
    rc, out = run(GH + ["pr", "view", str(number), "-R", slug, "--json", "headRefOid", "--jq", ".headRefOid"])
    return out.strip() if rc == 0 else ""


def own_diff(slug: str, sha: str) -> dict | None:
    """{file: the lines this PR adds and removes there} at sha, against main; None on a gh fault.

    Without the @@ lines and the context, so main's own edits merged into the branch are not
    a change of the PR. GitHub leaves the patch out for a very large file: its blob stands in.
    """
    rc, out = run(GH + ["api", f"repos/{slug}/compare/main...{sha}", "--jq",
                        "[.files[]|{f:.filename,p:.patch,s:.sha}]"])
    try:
        return {x["f"]: [ln for ln in x["p"].splitlines() if ln[:1] in "+-"] if x.get("p") else x.get("s")
                for x in json.loads(out)} if rc == 0 else None
    except (ValueError, KeyError, TypeError):
        return None


# The gating rows' locations, one a line, read by the owners of the row format in
# pr-verdict-lib.sh. The first version had its own pattern and took the `nonblocking` mark
# of a released major for a file name, so nothing could ever clear it (PR #1613 round 1).
GATING_LOCS = """. "$1" || exit 3
block="$(findings_block "$2")"; [ -n "$block" ] || exit 4
{ grep '^blocker|' <<<"$block"; _blocking_majors <<<"$block"; } | while IFS= read -r row; do
  findings_row_parts "$row" | sed -n 3p; done; exit 0"""


def gating_files(review: str) -> list | None:
    """The files the review's blockers and unreleased majors name; None when it has no findings block."""
    rc, out = run(["bash", "-c", GATING_LOCS, "gating-files", str(HERE / "pr-verdict-lib.sh"), review])
    if rc != 0:
        return None
    return [ln.replace("`", "").strip().split(":")[0].removeprefix("./") or "(no file)" for ln in out.splitlines()]


def open_major(slug: str, pr: dict) -> str | None:
    """The blocker or major of the last tool reviewer's refusal that has no fix and no answer.

    "" when none is open, None when GitHub could not be read. FIXED = the PR's own lines in
    the file it names changed since the refused head. ANSWERED = a later PR comment names that
    file; the next reviewer reads the comments. Both are proxies: they show that the author
    acted on it, not that he was right. That is the read's own question. Scar: PR 1508 fixed
    one of two majors at 623add6a, got a round for it, and was refused for the other.
    """
    recs = _verdict_records(slug, str(pr["number"]))
    last = max(recs, key=lambda r: str(r.get("ts") or ""), default={})
    if last.get("verdict") not in REFUSAL_VERDICTS:
        return ""
    named = gating_files(str(last.get("review")))
    if named is None:
        return "a finding that cannot be read"
    if not named:
        return ""
    then, today = own_diff(slug, str(last.get("head_sha"))), own_diff(slug, pr["headRefOid"])
    rc, out = run(GH + ["pr", "view", str(pr["number"]), "-R", slug, "--json", "comments"])
    try:
        said = [c["body"] for c in json.loads(out)["comments"]
                if c["createdAt"] > str(last.get("ts")) and not c["body"].startswith("## Verdict")]
    except (ValueError, KeyError, TypeError):
        return None
    if then is None or today is None or rc != 0:
        return None
    return next((f for f in named if then.get(f) == today.get(f)
                 and not any(Path(f).name in body for body in said)), "")


def reads_left(row: dict, slug: str, pr: dict, r: int) -> bool:
    """False when this head gets no further unread-head read (ASK-7973)."""
    key = read_key(slug, pr)
    seen = dict((row.get("unread_reads") or {}).get(key) or {"landed": 0, "fails": 0})
    if seen["landed"] >= (UNREAD_READS if r >= CLOSE_RUNG else UNREAD_READS - 1):
        return False
    # delta_review() just spent its DELTA_TRIES at this very head: that was the try.
    n, head = int(pr["number"]), pr["headRefOid"]
    delta = f"{slug}#{n}"
    if (int((row.get("delta_failed") or {}).get(delta, 0)) >= DELTA_TRIES
            and ((row.get("delta_reviewed") or {}).get(delta) or {}).get("head") == head):
        return False
    return True


def read_first(row: dict, slug: str, pr: dict) -> bool:
    """A capped PR whose green head can be read now goes first (ASK-7973).

    Scar: ASK-6173, 2026-12-24: kipi-system 1734 waited for consulting 1177 and hid
    1182, green and never read. A head already rung or refused elsewhere waits.
    """
    if pr.get("isDraft"):
        return False
    if _approved_waits().ci_word(pr.get("statusCheckRollup")) != "green":
        return False
    head = pr["headRefOid"]
    if head_read(slug, head):
        return False
    branch = pr.get("headRefName") or ""
    # The rung climb() would take: the closing rung has one read more (PR #1746 round 1).
    merged_at = last_merge(slug, issue_of_branch(branch)) if row.get("history") else ""
    if merged_at is None or not reads_left(row, slug, pr, next_rung(row, pr, merged_at, slug)):
        return False
    # Only a rung of its own branch waits for its rework; another lane may stand at the same sha.
    if any(isinstance(h, dict) and h.get("head") == head and h.get("branch", branch) == branch
           for h in row.get("history") or []):
        return False
    refusal = review_refusal(REVIEWS, slug, pr)
    return not (refusal and str(refusal.get("next_actor") or "").strip() != "cap-ladder.py")


def unread_head_review(issue: str, pr: dict, slug: str, row: dict, state: dict, r: int, sigs: list,
                     apply: bool, tgts: list, report: list) -> str:
    """One review of a head no reviewer with tools has read, before rung r. "" = take the step.

    Any other answer ends this run for the ticket; the caller enters it as the unread_head state.
    """
    n, head = int(pr["number"]), pr["headRefOid"]
    key = read_key(slug, pr)
    seen = dict((row.get("unread_reads") or {}).get(key) or {"landed": 0, "fails": 0})
    path = next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")
    if not path or not reads_left(row, slug, pr, r):
        return ""
    delta = f"{slug}#{n}"

    def out_of_tries() -> bool:
        if seen["fails"] < DELTA_TRIES:
            return False
        seen["fails"] = 0            # the next rung's head may be read again
        return True

    if out_of_tries():               # the last try was killed
        row["unread_reads"][key] = seen
        return ""

    def red(note: str) -> str:
        return f"{issue}: PR #{n}: {note}; the cap stays, {JOB} tries again at its next run"

    major = open_major(slug, pr)
    if major is None:                # a failed try as well: a diff GitHub never gives has an end
        if apply:
            seen["fails"] += 1
            row.setdefault("unread_reads", {})[key] = seen
            state[issue] = row
        out = red("could not read its diff or comments from GitHub")
        return "" if out_of_tries() else out
    if major:
        say(f"{issue}: PR #{n}: no review of {head[:10]}: the last refusal's major on {major} has no fix and no answer")
        return ""
    if not apply:
        return (f"[dry] {issue}: PR #{n}: no reviewer with tools has read {head[:10]}: would review it once "
                f"before rung {r} (read {seen['landed'] + 1} of {UNREAD_READS} on this branch)")
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("CAP_LADDER_REVIEWER"):
        return f"{issue}: REFUSED under pytest: CAP_LADDER_REVIEWER not redirected (live reviewer)"
    late = late_lane(issue, r - 1, report, during="the unread-head check")
    if late:
        return late
    raise_one_round(slug, n)
    # The try is written BEFORE the run and taken back when it lands, so a run that is
    # killed here (ASK-6247) is a failed try and not a free one.
    seen["fails"] += 1
    row.setdefault("unread_reads", {})[key] = seen
    state[issue] = row
    write_state(state)
    log = STATE.parent / "reviews" / f"{slug.replace('/', '_')}-pr-{n}-unread.log"
    # --full and the claude seat: the read exists for a reviewer with tools, and without --full
    # the reviewer reuses a record it already has at this head, a no-tools one included.
    rc = run_logged(REVIEWER + [str(n), "--repo", path, "--issue", issue, "--post", "--full"], log,
                    dict(os.environ, KIPI_FLEET_API_KEYS="0", KIPI_ROUTE_SEAT="claude"))   # bills the plan (ASK-4857)
    pr["headRefOid"] = live_head(slug, n) or head     # a push during the review
    heads = {head, pr["headRefOid"]}
    if not any(head_read(slug, h) for h in heads):
        out = red(f"the review of its unread head {head[:10]} could not finish (rc {rc}, log {log})")
        return "" if out_of_tries() else out
    seen.update(landed=seen["landed"] + 1, fails=0)
    write_state(state)
    rec = review_record(REVIEWS, slug, n)
    aw = _approved_waits()
    if rec.get("verdict") not in APPROVES or aw.approval_head(rec) not in heads:
        return ""
    # arm_retry_sweep() finds a PR whose arm did not take by this key (ASK-6802).
    ent = {"head": pr["headRefOid"], "at": now().isoformat(), "rc": rc}
    row.setdefault("delta_reviewed", {})[delta] = ent
    armed = arm_if_approved(issue, pr, slug, path, log, ent, report)
    mark_handled(state, issue, row, sigs, handled_head=aw.approval_head(rec))
    write_state(state)
    return f"{issue}: PR #{n}: its unread head {head[:10]} was reviewed once and approved{armed}; no step taken"


def _reviewed_only(slug: str, tgts: list) -> bool:
    return any(t.get("reviewed_only") for t in tgts if t.get("slug") == slug)


def cause_given(row: dict, pr: dict | None) -> bool:
    """True when a rung already ran at this head, or for this ticket when no PR is open."""
    head = (pr or {}).get("headRefOid") or ""
    return any(isinstance(e, dict) and (head in (e.get("head"), e.get("round_head")) if head
                                        else not e.get("pr") and not e.get("head"))
               for e in row.get("history") or [])


def try_open(row: dict, state_id: str, slug: str, pr: dict | None, again: bool = True) -> bool:
    """cap_states.tries_left, and a way on with no PR. The tries count per head and a new head opens them
    again; with no PR none can come, so one HTTP 502 left such a ticket at its cap for ever (ASK-3829).
    There the count starts anew when `again` holds: kept used up, each later success read as a failure."""
    if cap_states.tries_left(row, state_id, slug, pr):
        return True
    if pr or not again:
        return False
    row["states"].pop(cap_states._key(slug, pr, "", state_id), None)
    return True


def rested(row: dict) -> bool:
    """Time since the ladder last acted: how often a decision without a result, which pays a model, is asked again."""
    try:
        return (now() - datetime.fromisoformat(str(row.get("last_at")))).total_seconds() >= DECISION_AGAIN_HOURS * 3600
    except (TypeError, ValueError):
        return True


def climb(issue: str, sigs: list, t: dict, pr: dict | None, slug: str, state: dict,
          apply: bool, tgts: list, report: list, force_rung: int = 0) -> str:
    row = state.get(issue)
    if row is None:
        row = {}
        state[issue] = row
    merged_at = last_merge(slug, issue) if row.get("history") else ""
    if merged_at is None:
        wait = f"the merged PRs for {issue} could not be read"
        enter(report, row, "facts_unreadable", issue, pr, slug, wait, wait=True)
        return f"{issue}: {wait}, {NO_RUNG}"
    if pr and sigs and all(s.startswith("approvedmoved:") for s in sigs):
        if apply:
            prune_died(row, keep=f"{slug}#{pr['number']}")
        if cap_states.tries_left(row, "approved_then_moved", slug, pr):
            out = delta_review(issue, sigs, pr, slug, row, state, apply, tgts, report)
            if out is not None:
                if "which appeared while" in out:
                    enter(report, row, "lane_held", issue, pr, slug, out, wait=True)
                else:
                    enter(report, row, "approved_then_moved", issue, pr, slug, out,
                          red="no verdict record" in out or "used its tries" in out)
                return out
        elif cap_states.tries_used(row, "approved_then_moved", slug, pr) == int(
                cap_states.state_row("approved_then_moved").get("tries") or 0):
            out = (f"{issue}: the delta review used its tries at this head; the PR stays open, "
                   f"{NO_RUNG}")
            enter(report, row, "approved_then_moved", issue, pr, slug, out, red=True)
            return out
        # Its one delta review is spent, or its tries are used: a cap like any
        # other. After the tries, the unread head takes the normal path.
        sigs = [f"reviewcap:{slug}#{pr['number']}"]
    # NO WORKER, NO LATER RUNG (PR #1858 round 1). Rungs 2 to 4 hand their change to
    # linear-worker.sh, and the dispatcher enters only repositories with a dispatch row. The
    # ladder asked three times for a finish nobody could run, read the silence as "finish is
    # over" and closed the PR unworked. So there each head gets its cause, rung 1, once.
    unserved = _reviewed_only(slug, tgts)
    if unserved and cause_given(row, pr):
        wait = (f"{'PR #' + str(pr['number']) if pr else 'it'} waits for a builder: no worker enters {slug}, "
                "it has no dispatch row; its cause is on the ticket and nothing is closed")
        enter(report, row, "waits_for_rework", issue, pr, slug, wait, wait=True, own_used=0,
              actor="the builder start of cap-ladder.py (ASK-3829)")
        return f"{issue}: {wait}, {NO_RUNG}"
    if _no_mover_after_rung(issue, pr, row, sigs, slug):
        force_rung = 4
    if force_rung and finish_over(row, pr, slug) and not finish_taken(row, pr, slug):
        force_rung = CLOSE_RUNG
    # A RUNG THAT ALREADY ANSWERED THIS CAP OWES NO SECOND RUNG. If its clear
    # did not land, the same signatures come back on the next run; run the
    # clear again and wait instead of spending another rung and model call.
    last_rung = (row.get("history") or [{}])[-1]
    if not isinstance(last_rung, dict):
        last_rung = {}
    last_sigs = last_rung.get("sigs")
    last_head = str(last_rung.get("head") or "")
    head_now = (pr or {}).get("headRefOid") or ""
    same_spot = ((bool(pr) and bool(head_now) and last_head == head_now)
                 or (not pr and not last_rung.get("pr") and not last_head))
    if (not force_rung and same_spot and isinstance(last_sigs, list)
            and all(s in last_sigs for s in sigs)):
        ended = (cap_states.run_ended(slug, pr["number"], head_now,
                                      str(last_rung.get("at") or ""), RUNS)
                 if pr else False)
        if ended is None:
            wait = f"the worker run records for {issue} could not be read"
            enter(report, row, "facts_unreadable", issue, pr, slug, wait, wait=True)
            return f"{issue}: {wait}, {NO_RUNG}"
        if not ended and not waited_out(row, slug, pr, last_rung.get("rung")):
            note = f"rung {last_rung.get('rung')} answered this cap; the clear is run again"
            landed = not apply or clear_caps(issue)
            if apply:
                if landed:
                    last_rung["sigs"] = answered(last_sigs)
                shown = f"{issue}: {note}{'' if landed else ' and did not land, the cap stays'}; {NO_RUNG}"
            else:
                shown = f"[dry] {issue}: {note}; the clear is not run, {NO_RUNG}"
            enter(report, row, "waits_for_rework", issue, pr, slug,
                  note if apply else shown, wait=True, red=not landed)
            return shown
    # The close gate runs before ANY write for decide, including a pending close
    # retry. Scheduled runs report the refusal as a wait, not a spent rung.
    r = 1 if unserved else int(force_rung) if force_rung else next_rung(row, pr, merged_at, slug)
    if r >= CLOSE_RUNG:
        refusal = close_gate(issue, pr, slug, row, r, "", False)
        if refusal:
            enter(report, row, "finish_due", issue, pr, slug, refusal, wait=True)
            return f"{issue}: {refusal}, {NO_RUNG}"
    if apply:
        prune_died(row)     # the normal rung is taken: a died delta key is not retried, so it must not void the hold
    kind = sigs[0].split(":", 1)[0]
    why = f"{'redraft' if kind == 'redraftcap' else kind} cap ({', '.join(s.split(':', 1)[0] for s in sigs)})"
    if r == 1 or step0_capout(read_ledger().get(issue) or {}):
        d0 = rung_zero(issue, t, apply)
        if d0 and d0["kind"] == "RELEASE":
            out = release_step0(issue, apply, d0["why"])
            enter(report, row, "already_built", issue, pr, slug, out)
            return out
        if d0 and d0["kind"] == "HOLD":
            out = (f"{issue}: held by its {STEP0_LABEL} label, {NO_RUNG}; removing the label "
                   "lets rung 1 run")
            enter(report, row, "already_built", issue, pr, slug, out, wait=True)
            return out
        if d0:
            if not apply:
                out = f"[dry] {issue}: rung 0 would label it {STEP0_LABEL}, already built: {', '.join(d0['cites'])}; {NO_RUNG}"
                enter(report, row, "already_built", issue, pr, slug, out, wait=True)
                return out
            if not try_open(row, "already_built", slug, pr):
                out = f"{issue}: step 0 used its tries at this head; the PR stays open, {NO_RUNG}"
                enter(report, row, "already_built", issue, pr, slug, out, red=True)
                return out
            # The step-0 check takes up to KIPI_STEP0_TIMEOUT; a lane that started
            # meanwhile wins, as at every other rung (PR #899 round 1, finding 3).
            late = late_lane(issue, int(row.get("rung", 0)), report, during="the step-0 check")
            if late:
                enter(report, row, "lane_held", issue, pr, slug, late, wait=True)
                return late
            ok, note = step0().label_stop(issue, d0["res"], LEDGER + [str(ATTEMPTS)], SYNC)
            if not ok:
                out = f"{issue}: rung 0 {note}; the next run retries"
                enter(report, row, "already_built", issue, pr, slug, out, red=True, decision="LABEL")
                return out
            # The label is the stop now, so a capout step 0 wrote itself is
            # released: two stops on one ticket would need two undos.
            if step0_capout(read_ledger().get(issue) or {}):
                ledger(["clear-capout", issue])
            out = f"{issue}: rung 0 {note}; nothing canceled, {NO_RUNG}, the label holds it"
            enter(report, row, "already_built", issue, pr, slug, out,
                  decision="LABEL", cites=d0["cites"])
            return out
    # NO RUNG ON AN UNCHANGED HEAD (ASK-7774). The successor PR a rung opens carries
    # the old head, so its review caps on the same code: ASK-3678 took rungs 1-3
    # (PRs 1313, 1314, 1315) in 79 minutes, ASK-7553 rungs 1-2 in 21, with no new
    # commit. A cap on that successor, still at the head its rung was taken on,
    # waits for rework instead of spending the next rung.
    head = (pr or {}).get("headRefOid") or ""
    last = (row.get("history") or [{}])[-1]
    successor = bool(pr) and (str(last.get("new_pr") or "").rstrip("/").endswith(f"/pull/{pr['number']}")
                              or last.get("pr") == pr["number"])
    # The new-head round's own head waits like the rung's head (ASK-7787): the review
    # it bought already read this sha, so only a commit after it moves the work.
    if head and pr and last.get("round_pr") == pr["number"] and last.get("round_head") == head:
        successor, last = True, dict(last, head=head)
    # A worker attempts cap is an attempt that ran and failed, so it climbs (ASK-7787):
    # with no successor any more, the PR a rung kept is the one an attempt worked on.
    attempted = any(s.startswith("attempts:") for s in sigs)
    # Only a review cap on arrival is the round a rung bought; an attempts cap is the
    # worker's own stop on that new head, so it climbs (PR #1413 round 1, major).
    out = "" if attempted else new_head_round(issue, pr, slug, row, last, apply, tgts, report, state, sigs)
    if out:
        enter(report, row, "unread_head", issue, pr, slug, out, wait=True)
        return out
    rung_at = None
    if head and pr and not attempted and not force_rung:
        history = [entry for entry in reversed(row.get("history") or [])
                   if isinstance(entry, dict) and entry.get("head") == head]
        rung_at = next((entry for entry in history
                        if str(entry.get("pr")) == str(pr["number"])
                        or (entry.get("branch") and entry.get("branch") == pr.get("headRefName"))
                        or not entry.get("pr")), None)
        if rung_at is None and last.get("round_pr") == pr["number"] and last.get("round_head") == head:
            rung_at = last
    if rung_at is not None:
        since = str(rung_at.get("at") or "")
        ended = cap_states.run_ended(slug, pr["number"], head, since, RUNS)
        if ended is None:
            wait = f"the worker run records for {issue} could not be read"
            enter(report, row, "facts_unreadable", issue, pr, slug, wait, wait=True)
            return f"{issue}: {wait}, {NO_RUNG}"
        if not ended and not waited_out(row, slug, pr, rung_at.get("rung")):
            wait = f"rework on {head[:10]} (rung {rung_at.get('rung')} was taken at this head)"
            enter(report, row, "waits_for_rework", issue, pr, slug, wait, wait=True)
            return (f"{issue}: waiting on rework: PR #{pr['number']} is still at {head[:10]}, the head rung "
                    f"{rung_at.get('rung')} was taken on; the requeued worker run moves it, {NO_RUNG}")
        say(f"{issue}: " + ("a worker run ended at" if ended else "no worker run came for")
            + f" {head[:10]} with the head unmoved; the next rung follows")
    # THE READ BEFORE THE STEP, AND THE ONE PASS AT THE CLOSING RUNG (ASK-7786).
    unread = bool(head) and not head_read(slug, head)
    if unread:
        out = unread_head_review(issue, pr, slug, row, state, r, sigs, apply, tgts, report)
        if out:
            enter(report, row, "unread_head", issue, pr, slug, out, own_used=0, decision="READ",
                  red="the cap stays" in out)
            return out
        head = pr["headRefOid"]
        unread = not head_read(slug, head)
        if unread and not spared(row, slug, pr):
            row.pop("pending_close", None)     # a close decided at another head
            row.pop("pending_close_head", None)
    rec = review_record(REVIEWS, slug, pr["number"]) if pr else {}
    approved = bool(head) and (_approved_waits().approved_at(rec, head)
                               or head_approved(slug, head))
    if approved and not spared(row, slug, pr):
        # A close decided before the approval. Finishing it would skip the pass and cancel
        # approved work (found on merged PR 1613).
        row.pop("pending_close", None)
        row.pop("pending_close_head", None)
    act, gate = r, ""
    if r >= CLOSE_RUNG and not row.get("pending_close") and (unread or approved) and not spared(row, slug, pr):
        act = 3
        gate = (f"{head[:10]} " + ("is approved" if approved else "was read by no reviewer with tools")
                + f", so no closing step this once on {pr['headRefName']}: routed to rescope")
    sparing = act != r
    name = f"{rung_name(act)}, routed" if sparing else rung_name(r)
    if not apply:
        out = f"[dry] {issue}: would take rung {r} ({name}) on its {why}" + (f"; {gate}" if gate else "")
        if sparing:
            enter(report, row, "unread_head", issue, pr, slug, out, own_used=0, wait=True)
        elif r == 4:
            enter(report, row, "finish_due", issue, pr, slug, out, wait=True)
        elif r >= CLOSE_RUNG:
            if row.get("pending_close"):
                enter(report, row, "close_interrupted", issue, pr, slug, out)
            else:
                enter(report, row, "decide_due", issue, pr, slug, out)
        else:
            enter(report, row, "read_and_capped", issue, pr, slug, out, wait=True)
        return out
    if gate:
        say(f"{issue}: rung {r}: {gate}")
    opened = None
    if r < 4 and not cap_states.tries_left(row, "read_and_capped", slug, pr):
        out = f"{issue}: the capped rungs used their tries at this head; the PR stays open, {NO_RUNG}"
        if not pr:
            # Rungs 1 to 3 share this count when there is no PR. GitHub is asked first, before the RCA is paid.
            lane = f"{LANE_PREFIX}{issue.lower()}"
            opened = open_from_branch(slug, lane, t.get("title") or issue,
                                      f"{issue}, cap ladder rung {r} ({name}). Read the RCA comment on {issue} first.")
            out = f"{issue}: GitHub opened no PR from {lane} again; the cap stays, the next run asks it, {NO_RUNG}"
        if not try_open(row, "read_and_capped", slug, pr, bool(opened and opened[0])):
            enter(report, row, "read_and_capped", issue, pr, slug, out, red=True)
            return out

    if act >= CLOSE_RUNG:
        # A CLOSE THAT FAILED IS RETRIED AS DECIDED (PR #903 round 1, Codex P2).
        # Its reason may already be posted; a fresh decide() could answer another
        # way under a cancel comment, and spend another model run. The saved CLOSE
        # belongs to the head it was decided on: a moved head, or a row from before
        # pending_close_head, decides again.
        if pr:
            ok_live, head_live = _live_pr_head(slug, pr)
            if not ok_live:
                wait = f"the head of PR #{pr.get('number')} could not be read"
                enter(report, row, "facts_unreadable", issue, pr, slug, wait, wait=True)
                return f"{issue}: {wait}, {NO_RUNG}"
            pr = dict(pr, headRefOid=head_live)
        else:
            head_live = ""
        pending = row.get("pending_close")
        was_pending = bool(pending)
        d = pending
        if d:
            saved_head = str(row.get("pending_close_head") or "")
            if saved_head != head_live or pr and not saved_head:
                row.pop("pending_close", None)
                row.pop("pending_close_head", None)
                state[issue] = row
                d = None
                was_pending = False
        if not d:
            if ((row.get("decision") or {}).get("kind") == "NONE"
                    and not try_open(row, "decide_unusable", slug, pr, rested(row))):
                out = (f"{issue}: the unusable decision used its tries at this head; "
                       f"the PR stays open, {NO_RUNG}")
                enter(report, row, "decide_unusable", issue, pr, slug, out, red=True)
                return out
            if not try_open(row, "decide_due", slug, pr, rested(row)):
                out = f"{issue}: decide used its tries at this head; the PR stays open, {NO_RUNG}"
                enter(report, row, "decide_due", issue, pr, slug, out, red=True)
                return out
            # The decision carries the head it is made on, set before the model
            # is asked (finding-14).
            decide_head = head_live
            d = decide(issue, kind, why, pr, slug, tgts)
            if d is not None:
                d["decided_head"] = decide_head
        else:
            decide_head = str(row.get("pending_close_head") or "")
            if not try_open(row, "close_interrupted", slug, pr):
                out = (f"{issue}: the interrupted close used its tries at this head; "
                       f"the PR stays open, {NO_RUNG}")
                enter(report, row, "close_interrupted", issue, pr, slug, out, red=True)
                return out
        if d is None:
            note = "capped with no decision record: Fable produced no RCA; retried next run"
            if not pr:
                mark_handled(state, issue, row, sigs)    # rested() counts from here
            enter(report, row, "decide_due", issue, pr, slug, note, red=True, decision=None)
            return f"{issue}: rung {r}: no decision record (RED in the report); the cap stays"
        if d.get("kind") == "NONE":
            row.pop("finish", None)
            note = (f"{issue}: rung {r}: two unusable decision answers; the PR stays open, "
                    "no ticket was filed, and no history row was added")
            mark_handled(state, issue, row, sigs, decision={"kind": "NONE"},
                         handled_head=head_live)
            enter(report, row, "decide_unusable", issue, pr, slug, note,
                  red=True, decision="NONE")
            return note
        late = late_lane(issue, r - 1, report)
        if late:
            enter(report, row, "lane_held", issue, pr, slug, late, wait=True)
            return late
        # The decision run takes minutes: a commit pushed meanwhile is unread, so it is spared
        # once. After that pass a push during the decision does not stop the close, or an
        # author who pushes each time would never reach an end (ASK-7786).
        at = live_head(slug, pr["number"]) if pr else decide_head
        if at != decide_head and not spared(row, slug, pr):
            if at:
                spare(row, slug, pr)
                state[issue] = row
            note = f"PR #{pr['number']} is not at {decide_head[:10]} any more, or GitHub could not say"
            if at:
                enter(report, row, "unread_head", issue, pr, slug, note, own_used=0, red=True, decision=d["kind"])
            else:
                enter(report, row, "facts_unreadable", issue, pr, slug, note, red=True, decision=d["kind"])
            return f"{issue}: rung {r}: {note}; the cap stays, {JOB} reads the new head at its next run"
        if at and at != decide_head:
            decide_head = d["decided_head"] = at
            pr = dict(pr, headRefOid=at)
        out = apply_decision(issue, d, t, pr, slug, r, row,
                             state_id=("close_interrupted" if was_pending else "decide_due"),
                             decided_head=decide_head, state=state)
        if "retries" in out:
            if not pr:
                mark_handled(state, issue, row, sigs)    # rested() counts from here
            row.pop("pending_close", None)
            row.pop("pending_close_head", None)
            failed_post = "could not post its reason" in out
            failed_cancel = "posted its reason but the cancel failed" in out
            if d.get("kind") == "CLOSE" and (decide_head or not pr) and (failed_post or failed_cancel):
                row["pending_close"] = d
                row["pending_close_head"] = decide_head
            state[issue] = row
            if was_pending:
                enter(report, row, "close_interrupted", issue, pr, slug, out,
                      red=True, decision=d["kind"])
            else:
                enter(report, row, "decide_due", issue, pr, slug, out,
                      red=True, decision=d["kind"])
            return out
        branch = (pr or {}).get("headRefName") or f"{LANE_PREFIX}{issue.lower()}"
        row.pop("pending_close", None)
        row.pop("pending_close_head", None)
        row.pop("finish", None)
        mark_handled(state, issue, row, sigs, rung=r,
                     decision={k: v for k, v in d.items() if k != "text"})
        row["history"] = (row.get("history") or [])[-20:] + [
            {"rung": r, "name": rung_name(r), "at": now().isoformat(), "sigs": sigs,
             "rca": d.get("rca"), "decision": d["kind"],
             "pr": (pr or {}).get("number"), "branch": branch, "slug": slug}]
        state[issue] = row
        if was_pending:
            enter(report, row, "close_interrupted", issue, pr, slug, out,
                  red=PR_UNCLOSED in out, decision=d["kind"])
        else:
            enter(report, row, "decide_due", issue, pr, slug, out,
                  red=PR_UNCLOSED in out, decision=d["kind"])
        return out

    gate_line = gate_note(slug, pr)    # read before the rung moves anything
    rca_path, _ = rca(issue, kind, why, pr, slug)
    late = late_lane(issue, r - 1, report)
    if late:
        enter(report, row, "lane_held", issue, pr, slug, late, wait=True)
        return late
    if sparing:
        spare(row, slug, pr)
    if r < CLOSE_RUNG - 1:      # the count belongs to one climb; a merge on the branch starts a new one
        (row.get("finish_asks") or {}).pop(read_key(slug, pr or {}), None)
    elif r < CLOSE_RUNG:
        asked = finish_asks(row, slug, pr) + 1
        row.setdefault("finish_asks", {})[read_key(slug, pr or {})] = asked
    (row.get("states") or {}).pop(cap_states._key(slug, pr, head, WAIT_KEY), None)   # each rung has its own wait
    ledger(["claim-flag" if act == 2 else "clear-flag", issue, RUNNER_FLAG])
    if act == 3:
        run(SYNC + ["label", issue, "needs-scope"])
    # The PR's own branch wins. The lane name built from the ticket is only the
    # last fallback, when there is no PR at all (ASK-7911 named a branch that
    # does not exist).
    lane = f"{LANE_PREFIX}{issue.lower()}"
    branch = (pr or {}).get("headRefName") or lane
    body = (f"{issue}, cap ladder rung {r} ({name}). RCA: {rca_path or 'none produced'}. "
            f"Read the RCA comment on {issue} first: its STOP section names the approach that looped.")
    new_pr, kept_pr = "", None
    if not pr:      # a merge starts a new climb, and no head ends what the old one decided and counted
        row.pop("pending_close", None)
        row.pop("pending_close_head", None)
        for old in ("finish_due", "decide_due", "decide_unusable", "close_interrupted"):
            try_open(row, old, slug, pr)
    if pr and pr["headRefName"] == branch:
        # THE OPEN PR CONTINUES (ASK-7787). A rung brings an RCA, a runner flag or a new
        # Definition of Ready to the next attempt; its output is a commit on this branch,
        # never a new PR number. Closing this PR and opening a successor at the same head
        # lost its review state three times on ASK-7323. The one ladder round goes to this
        # PR, and the reviewer reuses its record until the head moves, so it is spent on
        # the next commit.
        kept_pr = int(pr["number"])
        raise_one_round(slug, kept_pr)
    else:
        ok, new_pr = opened or open_from_branch(slug, branch, t.get("title") or issue, body)
        if not ok:
            out = f"{issue}: rung {r} could not open a PR from {branch}; the cap stays, the next run retries"
            if r == 4:
                enter(report, row, "finish_due", issue, pr, slug, out, red=True, decision="RETRY")
            else:
                enter(report, row, "read_and_capped", issue, pr, slug, out, red=True, decision="RETRY")
            mark_handled(state, issue, row, sigs)
            return out
    landed = clear_caps(issue)
    if landed:
        sigs = answered(sigs)
    # A SUFFIX LANE IS NOT THE WORKER'S (PR #982 round 1, major 2). linear-worker.sh
    # works sana/<id> only and finds its PR with --head sana/<id>, so a requeue
    # would start a fresh attempt beside the successor and leave it orphaned.
    # The opener runs the reviewer instead, once, as delta_review() does.
    # No successor (the branch held nothing ahead of main) is nothing to review:
    # the ticket is requeued like a bare lane, or it would sit with no PR and no
    # attempt, so it could never cap again (PR #982 round 2, finding B).
    # Rung 4 is the one exception: it works the PR's own branch, so the worker
    # finds that suffix lane and the requeue belongs to it.
    # Nor is a PR in a repository no worker enters: the requeued ticket would reach a
    # worker of another repository, which starts a new branch there.
    suffix = unserved or (r != 4 and bool(pr) and bool(new_pr or kept_pr)
                          and not title_mapped(pr) and branch.lower() != lane)
    reviewed = (review_successor(issue, slug, new_pr, tgts, report, r) if new_pr else
                f"none at {head[:10]}, the head already reviewed; the next commit gets the ladder round"
                ) if suffix else ""
    if not suffix:
        if r == 4:
            row["finish"] = {"pr": int(pr["number"]) if pr else None,
                             "branch": branch, "head": head, "at": now().isoformat()}
            state[issue] = row
            # The worker may pick the ticket the moment the requeue lands, so the
            # finish row is durable first.
            write_state(state)
        run(SYNC + ["requeue", issue, "--exit", f"cap-ladder-rung-{r}",
                    "--why", f"{why}; rung {r} ({name}); RCA {rca_path or 'none'}", "--agent", "sana"])
    if act == 3:
        run(DRAFTER + ["--issue", issue, "--limit", "1", "--apply"], timeout=900)
    note = (f"**Cap ladder, rung {r} ({name}).** {issue} hit a {why}. RCA: {rca_path or 'none produced'}. "
            + (f"New PR {new_pr} on {branch}, which is kept. " if new_pr else "")
            + (f"PR #{kept_pr} stays open on {branch}; the next commit there is reviewed on it "
               f"(one ladder round). " if kept_pr else "")
            + (f"No PR is open: {branch} opens one when a commit moves it. "
               if not new_pr and not kept_pr else "")
            + (f"Not requeued now: linear-worker.sh works {lane} only, so a requeue would start a fresh "
               f"attempt beside this PR. Review of the new PR: {reviewed}. If that review asks for changes, "
               f"pr-owner.py takes the PR after 48h and may close it and requeue {issue} on {lane}. "
               if suffix and not unserved else "")
            + (f"Not requeued: no worker enters {slug}, so it waits for a builder. " if unserved else "")
            + ("The next attempt runs on the other runner (Codex). " if act == 2 else "")
            + ("The Definition of Ready is rewritten by linear-dor-drafter.py in this run. " if act == 3 else "")
            + (f"Opus with tools finishes this PR on its own branch, lands it or cuts it to the part "
               f"that is ready; if it caps again the ladder takes decide, which can close it. "
               if r == 4 else "")
            + ("" if unserved else next_step_line(r)))
    run(SYNC + ["progress", issue, note, "--agent", "sana"])
    # The state is written LAST: a run that dies above leaves the rung unspent.
    mark_handled(state, issue, row, sigs, rung=r, handled_head=head)
    if r != 4:
        row.pop("finish", None)
    row["history"] = (row.get("history") or [])[-20:] + [
        {"rung": r, "name": rung_name(r), "at": now().isoformat(), "sigs": sigs,
         "rca": rca_path, "new_pr": new_pr, "head": head, "pr": kept_pr, "branch": branch,
         "slug": slug}]
    if r == 4:
        row.pop("finish_reopen", None)
    state[issue] = row
    out = (f"{issue}: rung {r} ({name}) taken on its {why}" + (f", new PR {new_pr}" if new_pr else "")
           + (f", PR #{kept_pr} continues at {head[:10]} (no new PR)" if kept_pr else "")
           + ("" if new_pr or kept_pr else ", no new PR")
           + ("" if landed else "; the draft was not handed back, the cap stays")
           + gate_line)
    if r == 4:
        enter(report, row, "finish_due", issue, pr, slug, out, red=not landed)
    elif sparing:
        enter(report, row, "unread_head", issue, pr, slug, out, own_used=0)
    else:
        enter(report, row, "read_and_capped", issue, pr, slug, out, red=not landed)
    return out


def _open_pr_on_branch(slug: str, branch: str):
    """The open PR on branch, None when none, or "unreadable" on a gh/parse fault."""
    rc, out = run(GH + ["pr", "list", "-R", slug, "--state", "open", "--limit", "200",
                        "--json", "number,headRefName,url,state"])
    if rc != 0:
        return "unreadable"
    try:
        rows = json.loads(out or "[]")
    except ValueError:
        return "unreadable"
    if not isinstance(rows, list):
        return "unreadable"
    return next((p for p in rows if isinstance(p, dict) and p.get("headRefName") == branch), None)


def release(issue: str, row: dict, t: dict, slug: str, ev: str, apply: bool) -> str:
    if not apply:
        return f"[dry] {issue}: would re-enter on {ev}"
    # release() has no PR argument: the branch is the one the hold was made on.
    branch = ((row.get("snapshot") or {}).get("branch")
              or f"{LANE_PREFIX}{issue.lower()}")
    # A hold no longer closes its PR, so re-entry must not open a second one on
    # the same branch. Reuse the open PR when there is one. A read fault is not
    # "no PR": it waits rather than risking a second PR.
    existing = _open_pr_on_branch(slug, branch)
    if existing == "unreadable":
        return f"{issue}: {ev}, but the open PRs on {branch} could not be read; still held, the next run retries"
    if existing:
        ok, new_pr = True, str(existing.get("url")
                               or f"https://github.com/{slug}/pull/{existing.get('number')}")
    else:
        ok, new_pr = open_from_branch(slug, branch, t.get("title") or issue,
                                      f"{issue} re-enters after its BLOCKED-ON hold: {ev}.")
    if not ok:
        return f"{issue}: {ev}, but no PR would open from {branch}; still held, the next run retries"
    ledger(["clear-flag", issue, HOLD_FLAG])
    run(SYNC + ["requeue", issue, "--exit", "cap-ladder-event", "--why", ev, "--agent", "sana"])
    run(SYNC + ["progress", issue, f"**Re-entered** by {JOB}: {ev}." + (f" New PR {new_pr} on {branch}." if new_pr else "")
                + " If it caps again, the ladder asks for a new decision.", "--agent", "sana"])
    row["held"] = False
    row["reentered_on"] = ev
    return f"{issue}: re-entered on {ev}"


# climb()'s own words for a rung it tried and could not take (its return lines).
CLIMB_FAILED = re.compile(r"could not|the cap stays|no decision record")


def _job_effect():
    """job_effect.py beside this file, the one writer of job receipts (ASK-7791)."""
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location("job_effect", Path(__file__).resolve().parent / "job_effect.py")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def finish_record_verb(argv: list) -> int:
    ap = argparse.ArgumentParser(prog="cap-ladder.py finish-record")
    ap.add_argument("--issue", required=True)
    ap.add_argument("--slug", required=True)
    ap.add_argument("--pr", required=True, type=int)
    ap.add_argument("--branch", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--outcome", required=True)
    ap.add_argument("--head", required=True)
    args = ap.parse_args(argv)
    row = {"issue": args.issue, "slug": args.slug, "pr": args.pr,
           "branch": args.branch, "run_id": args.run_id,
           "outcome": args.outcome, "head": args.head}
    record_finish_run(finish_runs_path(), row)
    print(f"cap-ladder: finish record for {args.slug} PR #{args.pr} ({args.outcome})")
    return 0


def run_record_verb(argv: list) -> int:
    ap = argparse.ArgumentParser(prog="cap-ladder.py run-record")
    ap.add_argument("--issue", default="")
    ap.add_argument("--slug", required=True)
    ap.add_argument("--pr", required=True, type=int)
    ap.add_argument("--branch", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--kind", required=True, choices=("rework", "finish"))
    ap.add_argument("--outcome", required=True)
    ap.add_argument("--head-before", required=True)
    ap.add_argument("--head-after", required=True)
    ap.add_argument("--at", default="")
    args = ap.parse_args(argv)
    row = {"at": args.at or now().isoformat(), "run_id": args.run_id, "kind": args.kind,
           "slug": args.slug, "pr": args.pr, "branch": args.branch,
           "head_before": args.head_before, "head_after": args.head_after,
           "outcome": args.outcome}
    cap_states.record_run(RUNS, row)
    print(f"cap-ladder: run record for {args.slug} PR #{args.pr} ({args.kind}, {args.outcome})")
    return 0


def main(argv=None) -> int:
    SPENT_ISSUES.clear()
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["finish-record"]:
        return finish_record_verb(raw[1:])
    if raw[:1] == ["run-record"]:
        return run_record_verb(raw[1:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write; without it, print the plan")
    ap.add_argument("--limit", type=int, default=5, help="caps climbed per run (bounds RCA spend)")
    ap.add_argument("--resolve", metavar="ASK_ID|ISSUE", help="resolve one founder ask (by id, or the newest for an issue), then exit")
    ap.add_argument("--note", default="", help="with --resolve: what was decided")
    ap.add_argument("--by", default="", help="with --resolve: who decided (kept with the process context)")
    ap.add_argument("--founder-ask", nargs=3, metavar=("ISSUE", "KIND", "ASK"),
                    help="add one ask to the morning status file (other jobs call this), then exit; records only, never sends")
    ap.add_argument("--send-asks", action="store_true",
                    help="send every unsent ask to chief's phone gate as one message, then exit (the one sender)")
    ap.add_argument("--refold", nargs="+", metavar="ISSUE",
                    help="undo a SPLIT on these parents: reopen the closed PR, fold the children back, "
                         "clear the rung; dry unless --apply")
    ap.add_argument("--issue", metavar="ISSUE",
                    help="run this same loop, with every guard, for one capped issue now")
    ap.add_argument("--rung", choices=("rca", "runner", "rescope", "finish", "decide"),
                    help="with --issue: take this named rung. The scheduled run takes decide "
                          "once finish ran on this PR or its asks are used; "
                          "a hand run needs --rung decide to take it")
    ap.add_argument("--fixture", nargs="?", const="", metavar="WORKER_LOG",
                     help="fixture run: read caps from the worker log's refusals "
                          "(default CAP_LADDER_WORKER_LOG), then apply rung 0")
    args = ap.parse_args(raw)
    if args.rung and not args.issue:
        ap.error("--rung needs --issue")
    # FIRST, before any verb that writes (round 2, minor: --resolve and
    # --founder-ask ran above this and wrote the real status file under pytest).
    # EVERY LIVE PATH, NOT ONE PROXY (PR #687 review, minor 4). This keyed on
    # CAP_LADDER_STATE alone, which does not control the status file, so a test
    # that redirected state but not status wrote the founder's real
    # morning-status.jsonl. It held only because the suite also sets HOME.
    missing = [v for v in LIVE_VARS if not os.environ.get(v)]
    if os.environ.get("PYTEST_CURRENT_TEST") and missing:
        print(f"cap-ladder: REFUSED under pytest: {', '.join(missing)} not redirected (live data path)",
              file=sys.stderr)
        return 4
    if args.resolve:
        # NEVER "resolved" WHEN NOTHING WAS (round 3: the command the brief prints
        # said success while the hold stayed). No open match is exit 1.
        if not status_resolve(args.resolve, args.note, by=args.by):
            print(f"cap-ladder: no open ask matches {args.resolve}; nothing was resolved", file=sys.stderr)
            return 1
        print(f"cap-ladder: 1 ask for {args.resolve} resolved; a hold that waits on it re-enters "
              f"at {JOB}'s next run")
        return 0
    if args.founder_ask:
        i, k, a = args.founder_ask
        # A CLOSED TICKET ASKS NOTHING (PR #687 round 4, major). The ask was listed,
        # and the next scheduled sweep resolved it as moot, often before the founder
        # saw it. An unreadable ticket is not refused: the sweep reads it again.
        t = ticket(i)
        if t and t.get("state_type") in DEAD_TYPES:
            print(f"cap-ladder: {i} is {t['state_type']} in Linear; no ask listed", file=sys.stderr)
            return 1
        before = {r.get("id") for r in _status_rows()}
        got = status_add(i, k, a, source="cap-ladder.py --founder-ask")
        print(f"cap-ladder: the same ask is already listed ({got})" if got in before else f"cap-ladder: ask added ({got})")
        # RECORD ONLY. No call to chief on this path (RCA rca-founder-ask-send-three-rounds-2026-11-12.md):
        # callers bound this process at 60 s and cannot catch a timeout. `--send-asks` sends.
        return 0
    if args.send_asks:
        print("cap-ladder: " + notify_new_asks(True))
        return 0
    if args.refold:
        # The same non-blocking lock as a scheduled --apply run. A dry refold
        # takes no lock, because it writes nothing.
        if not args.apply:
            return refold(args.refold, False)
        lock_path = STATE.with_suffix(".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(lock_path, "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                say("another cap-ladder run holds the lock; this one exits")
                return 0
            return refold(args.refold, True)

    left = []
    tgts = targets(left)
    project_slug = {t["project"]: t["slug"] for t in tgts if t.get("project")}
    prs_by_issue, slug_by_pr = {}, {}
    listed = [(tg["slug"], pr) for tg in tgts for pr in open_prs(tg["slug"])]
    named = {issue_of_pr(p.get("headRefName", ""), p.get("title", "")) for _, p in listed}
    # A PROJECT THAT HAS NOT STARTED COSTS NOTHING. Founder, 2026-12-28: "The stuck tickets
    # should be read to work when I start their projects". So a paused project's change is
    # named and nothing else: a cause or a review is spend too. Nothing is recorded, so the
    # first run after the file goes works it as a new cap.
    paused = {t["slug"]: file for t in tgts
              if (file := _pr_owner().pause_file(t.get("path", ""), t["slug"]))}
    ledger_now = read_ledger()
    resting, started = {}, []
    for slug, pr in listed:
        file = paused.get(slug, "")
        if not file:
            started.append((slug, pr))
            continue
        issue = issue_of_pr(pr.get("headRefName", ""), pr.get("title", ""))
        capped = (not args.issue or args.issue == issue) and cap_sigs(
            ledger_now.get(issue) or {}, slug, pr["number"], head=pr.get("headRefOid", ""),
            branch=pr.get("headRefName", ""), issue=issue)
        release_text = (founder_release(issue) if args.issue and args.issue == issue
                        and not title_mapped(pr) and capped else "")
        if release_text:
            say(f"{slug}#{pr['number']}: released, this hand run works it: {release_text}")
            started.append((slug, pr))
            continue
        if issue and not title_mapped(pr):     # a title only names a ticket; its own project decides
            resting[issue] = file
        if capped:
            say(f"{slug}#{pr['number']}: ready, waits for the project start: {file}")
    listed = started
    if not args.issue:
        for line in left + coverage_lines(tgts, listed):
            say(line)
    # BRANCH FIRST, TITLE SECOND (PR #913 round 1, finding 3): a newer PR whose
    # title mentions ASK-1 must never shadow ASK-1's own sana/ask-1 PR.
    # WHICH LANE PR IS THE ISSUE'S (PR #982 rounds 1-2). Rungs act on sana/<id>-<suffix>
    # PRs now, and ladder_owns() claims a capped one, so the pick must never leave
    # a claimed PR unseen (round 2, finding A: a suffix PR with its own review cap
    # sat behind an uncapped bare-lane PR, owned by the ladder and moved by no one).
    # Order: a lane PR with a cap OF ITS OWN whose green head can be read now,
    # then the other own-cap lane PRs (bare, suffix), then the bare lane, then a
    # suffix lane, then a title-mapped PR. The sort is stable, so list order breaks
    # ties (ASK-7973). gh's list order never decides (round 1, 3).
    state_now = read_state()
    own_capped = set()                 # ASK-7973: rank() runs once per PR, in the sort key

    def rank(slug: str, pr: dict) -> int:
        b = pr.get("headRefName", "")
        if title_mapped(pr):
            return 5
        issue = issue_of_branch(b)
        sigs = cap_sigs(ledger_now.get(issue) or {}, slug, pr["number"], head=pr.get("headRefOid", ""),
                        branch=b, issue=issue)
        own = any(x.startswith(PR_CAP_KINDS) for x in sigs)
        bare = b.lower() == f"{LANE_PREFIX}{issue.lower()}"
        if own:
            own_capped.add((slug, pr["number"]))
            if _reviewed_only(slug, tgts) and cause_given(state_now.get(issue) or {}, pr):
                return 6               # it only waits for a builder: the ticket's next change has the turn
            if read_first(state_now.get(issue) or {}, slug, pr):
                return 0
            return 1 if bare else 2
        return 3 if bare else 4

    further_capped = {}
    for slug, pr in sorted(listed, key=lambda item: rank(*item)):
        issue = issue_of_pr(pr.get("headRefName", ""), pr.get("title", ""))
        if issue and issue not in prs_by_issue:
            prs_by_issue[issue] = pr
            slug_by_pr[(issue, pr["number"])] = slug
        elif issue and (slug, pr["number"]) in own_capped:
            further_capped.setdefault(issue, []).append(f"{slug}#{pr['number']}")
    for issue, waiting in further_capped.items():
        chosen = prs_by_issue[issue]
        chosen_slug = slug_by_pr[(issue, chosen["number"])]
        say(f"{issue}: this run works PR {chosen_slug}#{chosen['number']}; "
            f"further capped PRs wait for their turn: {', '.join(waiting)}")

    # --issue: SAY THE NEXT STEP BEFORE ANY WRITE (no surprise close). The PR is
    # matched above, and the checks below run before carry_sweep, risk_sweep or
    # any state, Linear, review or GitHub write. The issue need not be in caps.
    if args.issue:
        pr = prs_by_issue.get(args.issue)
        if not pr:
            if args.issue in resting:
                return 0
            say(f"{args.issue}: no open PR; there is no PR for a rung to close")
        else:
            slug = slug_by_pr[(args.issue, pr["number"])]
            row = read_state().get(args.issue) or {}
            merged_at = last_merge(slug, args.issue) if row.get("history") else ""
            if merged_at is None:
                say(f"{args.issue}: the merged PRs for {args.issue} could not be read, {NO_RUNG}")
                return 0
            # The same answer climb() gives, or the printed step and the taken one differ.
            r = next_rung(row, pr, merged_at, slug)
            if _no_mover_after_rung(args.issue, pr, row, cap_sigs(
                    ledger_now.get(args.issue) or {}, slug, pr["number"],
                    head=pr.get("headRefOid", ""), branch=pr.get("headRefName", ""), issue=args.issue), slug):
                r = CLOSE_RUNG if finish_over(row, pr, slug) and not finish_taken(row, pr, slug) else 4
            name = rung_name(r)
            head = str(pr.get("headRefOid") or "")
            unread = bool(head) and not head_read(slug, head)
            first = unread and not spared(row, slug, pr)
            say(f"{args.issue}: next rung: {name}; it "
                + (f"can close PR #{pr['number']}" if r >= CLOSE_RUNG and not first
                   else f"cannot close PR #{pr['number']}")
                + (f" now: no reviewer with tools has read {head[:10]}, so it is read or spared first"
                   if first else ""))
            if args.rung and args.rung != name:
                say(f"{args.issue}: refused: the next rung is {name}, not {args.rung}")
                return 5
            if r >= CLOSE_RUNG:
                refusal = close_gate(args.issue, pr, slug, row, r, args.rung or "", True)
                if refusal:
                    say(f"{args.issue}: {refusal}")
                    return 5

    caps = find_caps(ledger_now, prs_by_issue, slug_by_pr)
    # Only with no open PR, paused and title-mapped ones too: a PR has its own end, and a
    # close must never hit a ticket whose PRs are at work (ASK-3829 itself was spent).
    for issue, sig in spent_tickets().items():
        if issue in named or args.issue not in (None, issue):
            continue
        if project_slug.get((ticket(issue) or {}).get("project", ""), "") not in UNREAD_REPOS:
            caps.setdefault(issue, []).append(sig)
            SPENT_ISSUES.add(issue)
    for issue, pr in list(prs_by_issue.items()):
        # A title-mapped PR moves only on a cap of its own; a ticket-only cap
        # climbs with no PR, as it did before title mapping.
        if title_mapped(pr) and not any(s.startswith(PR_CAP_KINDS) for s in caps.get(issue, [])):
            prs_by_issue.pop(issue)
    # --issue: NO CLOCK, SAME GUARDS (founder 2026-11-27: "identify any unneeded
    # holds, waits for a time of day you dont need ... and remove them"), so one
    # capped ticket need not wait for the next 2-hourly run. It is a filter on this loop, not a second loop: PR #893's --rung0
    # was one, and it skipped lane_hold and live() (round 3, finding 1).
    if args.issue:
        caps = {k: v for k, v in caps.items() if k == args.issue}
    fixture_mode = args.fixture is not None
    worker_log = Path(args.fixture) if args.fixture else WORKER_LOG
    refusal_causes, _, refusal_tests = worker_refusal_scan(worker_log)
    if fixture_mode:
        for issue, check in refusal_causes.items():
            caps.setdefault(issue, [f"worker-refusal:{check}"])
    if paused:
        for issue in list(caps):
            if prs_by_issue.get(issue):
                continue
            if issue in resting:
                caps.pop(issue)
                continue
            t = ticket(issue)
            if not t or t.get("state_type") in DEAD_TYPES:
                continue
            file = paused.get(project_slug.get(t.get("project", ""), ""), "")
            if file:
                say(f"{issue}: ready, waits for the project start: {file}")
                caps.pop(issue)
    fleet_groups = fleet_refusal_groups(refusal_causes, tests=refusal_tests)
    # None = the log was not read: then no fleet hold is released on its account.
    # (PR #1381 review, minor: an existing file that fails to read is unread too.)
    live_fleet = fleet_groups if refusal_tests is not None else None
    active = {check: issues for check, issues in fleet_groups.items()
              if any(issue in caps for issue in issues)}
    if args.issue:
        active = {check: [i for i in issues if i == args.issue]
                  for check, issues in active.items()}
        active = {check: issues for check, issues in active.items() if issues}
    fleet_checks = {issue: check for check, issues in active.items() for issue in issues}
    group_targets = {}
    fleet_targets = {}
    state = read_state()
    report: list = []
    lock_path = STATE.with_suffix(".lock")
    # A DRY RUN TAKES NO LOCK (ASK-7814). The lock is non-blocking, so a dry run from the
    # pinned checkout that held it made the scheduled --apply run exit "another cap-ladder
    # run holds the lock". A dry run writes nothing, so it needs no exclusion.
    if args.apply:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
    with (open(lock_path, "w") if args.apply else contextlib.nullcontext()) as lock:
        try:
            if lock is not None:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            say("another cap-ladder run holds the lock; this one exits")
            return 0
        done = 0
        review_starts = 0
        dead: list = []
        effect_planned = effect_failed = 0
        # The fleet ticket writer is a write too: it happens under the same lock.
        for check, issues in sorted(active.items()):
            target, line, digested = file_fleet_ticket(check, issues, args.apply)
            say(line)
            if target:
                group_targets[check] = target
            if digested:
                # NO HOLD ON THE DIGEST (ASK-7774): it is a held ticket no script works,
                # so a BLOCKED-ON it is a wait with no end. The tickets climb as if the
                # check were not fleet-wide; the digest still counts the alert.
                for issue in issues:
                    fleet_checks.pop(issue, None)
        fleet_targets = {issue: group_targets[check] for issue, check in fleet_checks.items()
                         if check in group_targets}
        # Both sweeps write, post and start reviews, so both live behind the lock.
        sweep_listed = listed
        if args.issue:
            sweep_listed = [(s, p) for s, p in listed
                            if issue_of_pr(p.get("headRefName", ""), p.get("title", "")) == args.issue]
        for line in carry_sweep(sweep_listed, tgts, args.apply):
            say(line)
        for line in risk_sweep(sweep_listed, tgts, args.apply, state, report):
            say(line)

        def over_limit_review(issue: str, row: dict, pr, slug) -> None:
            say(f"{issue}: over the limit of {args.limit}; its review runs at the next run")

        order = sorted(caps, key=lambda issue: (
            slug_by_pr.get((issue, prs_by_issue[issue]["number"]), "") not in FIRST_SLUGS
            if prs_by_issue.get(issue) else True, issue))

        def one(only: str) -> None:
          # ASK-7786: ten spaces on purpose, so the body below and its continue
          # stay at twelve.
          nonlocal done, review_starts, effect_planned, effect_failed
          for issue in (only,):
            sigs = sorted(caps[issue])
            row = state.get(issue) or {}
            pr = prs_by_issue.get(issue)
            listed_pr = pr
            slug = slug_by_pr.get((issue, pr["number"])) if pr else ""
            t = ticket(issue)
            if t is None:
                note = f"{issue} could not be read from Linear"
                enter(report, row, "facts_unreadable", issue, pr, slug, note, wait=True)
                state[issue] = row
                continue
            if not slug:
                slug = project_slug.get(t.get("project", ""), "")
            if pr:
                listed_pr = pr
                ok_head, live_head = _live_pr_head(slug, pr)
                if not ok_head:
                    note = f"the head of PR #{pr['number']} could not be read"
                    say(f"{issue}: {note}, {NO_RUNG}")
                    enter(report, row, "facts_unreadable", issue, pr, slug, note, wait=True)
                    state[issue] = row
                    continue
                if live_head != (pr.get("headRefOid") or ""):
                    pr = dict(pr, headRefOid=live_head)
                    prs_by_issue[issue] = pr
                if review_record_fault(REVIEWS, slug, pr["number"]):
                    note = f"the review record for PR #{pr['number']} does not parse"
                    enter(report, row, "facts_unreadable", issue, pr, slug, note, wait=True)
                    state[issue] = row
                    continue
                pending_reopen = row.get("finish_reopen")
                if (args.apply and isinstance(pending_reopen, dict)
                        and pending_reopen.get("head") == pr.get("headRefOid")
                        and not pending_reopen.get("commented")):
                    ok, detail = _reopen_for_finish(issue, pr, slug, row, state,
                                                    str(pending_reopen.get("reason") or ""))
                    if not ok:
                        enter(report, row, "done_not_landed", issue, pr, slug,
                              f"the reopen is not complete: {detail}", wait=True, red=True)
                        report[-1]["_effect_planned"] = True
                        effect_planned += 1
                        effect_failed += 1
                        state[issue] = row
                        continue
                    state[issue] = row
            if slug:
                merged_read = last_merge(slug, issue)
                if merged_read is None:
                    note = f"the merged PRs for {issue} could not be read"
                    say(f"{issue}: {note}, {NO_RUNG}")
                    enter(report, row, "facts_unreadable", issue, pr, slug, note, wait=True)
                    state[issue] = row
                    continue
            if t.get("state_type") in DEAD_TYPES:
                if not pr:
                    # A CLOSED TICKET IS NOT A CAP (ASK-7774): its attempts-ledger row
                    # still matches cap_sigs, and 18 of the "21 capped" on 2026-12-21
                    # were Done or Canceled tickets skipped here with no line.
                    dead.append(issue)
                    enter(report, row, "ticket_closed_no_pr", issue, None, slug,
                          f"{issue} is {t.get('state_type')} in Linear and has no open PR", wait=True)
                    state.pop(issue, None)
                    continue
            if not slug:
                say(f"{issue}: project {t.get('project') or '(none)'} has no dispatch target; "
                    "the router tickets (ASK-3959, ASK-3958) own that, the ladder waits")
                enter(report, row, "no_target", issue, pr, "",
                      "routing (ASK-3959, ASK-3958)", wait=True)
                state[issue] = row
                continue
            # A LIVE LANE IS NOT CLIMBED (ASK-4395), and it is checked before the
            # limit, so it spends no rung and no slot. See lane_hold.
            held_by = lane_hold(issue)
            if held_by:
                say(f"{issue}: {held_by}; the rung is not spent, the ladder looks again at its next run")
                enter(report, row, "lane_held", issue, pr, slug, held_by, wait=True)
                state[issue] = row
                continue
            if live(issue, pr):
                say(f"{issue}: a run is live on it; the ladder looks again at its next run (every 2h)")
                enter(report, row, "run_live", issue, pr, slug,
                      "a run is live on it; the ladder looks again at its next run", wait=True)
                state[issue] = row
                continue
            # APPROVED AT ITS HEAD IS NOT CAPPED WORK (ASK-3866). Before the closed-ticket
            # path on purpose: a canceled or Done ticket does not outrank an approval of
            # the PR's own head, and pr-owner.py already merges an approved, green PR
            # whatever its ticket says. No rung is spent and nothing is stamped, so the
            # next run reads it again: CI red, a moved head or a conflict climbs as today. An open
            # PRD OS order is GitHub's blind spot (ASK-3829): climb, but never close an approved PR.
            kept = waits_on_github(slug, pr)
            stuck = False
            if kept and t.get("state_type") not in DEAD_TYPES and order_open(slug, pr, tgts):
                if not finish_over(row, pr, slug):
                    say(f"{issue}: its PRD OS order is still open; the ladder takes the next rung")
                    kept = ""
                else:
                    kept += "; its PRD OS order is still open and every rung is used"
                    stuck = True
            if kept:
                say(f"{issue}: {kept}; no rung is spent, the ladder looks again at its next run")
                enter(report, row, "approved_waits", issue, pr, slug, kept, wait=True, red=stuck)
                if stuck:   # this state has no tries that run out, so its end is counted here (PR #1930 round 1)
                    report[-1]["_effect_planned"] = True
                    effect_planned += 1
                    effect_failed += 1
                state[issue] = row
                continue
            # THE PR IS THE UNIT OF WORK, NOT THE TICKET (ASK-7106). After lane_hold
            # and live on purpose: a close is a write to a PR a live lane may be
            # merging (PR #1230 round 1).
            force_finish = bool(
                pr and isinstance(row.get("finish_reopen"), dict)
                and row["finish_reopen"].get("head") == (pr or {}).get("headRefOid"))
            if pr and t.get("state_type") in DEAD_TYPES:
                seen: dict = {}
                verdict = closed_ticket_pr(issue, t, pr, slug, args.apply, report,
                                           int(row.get("rung", 0)), seen=seen, row=row, state=state)
                if verdict == "done":
                    if seen.get("state") == "facts_unreadable":
                        enter(report, row, "facts_unreadable", issue, pr, slug,
                              seen.get("note", ""), wait=True)
                    else:
                        enter(report, row, "done_not_landed", issue, pr, slug,
                              seen.get("note", ""), wait=True, red=True)
                        report[-1]["_effect_planned"] = True
                        effect_planned += 1
                        effect_failed += 1
                    state[issue] = row
                    continue
                if verdict == "finish":
                    enter(report, row, "done_not_landed", issue, pr, slug, seen.get("note", ""))
                    state[issue] = row
                    force_finish = True
                elif verdict == "closed":
                    if seen.get("state") == "superseded":
                        enter(report, row, "superseded", issue, pr, slug, seen.get("note", ""))
                    else:
                        enter(report, row, "ticket_canceled", issue, pr, slug, seen.get("note", ""))
                    state.pop(issue, None)
                    continue
                elif verdict == "retry":
                    if seen.get("state") == "facts_unreadable":
                        enter(report, row, "facts_unreadable", issue, pr, slug,
                              seen.get("note", ""), wait=True)
                    elif seen.get("state") == "superseded":
                        enter(report, row, "superseded", issue, pr, slug, seen.get("note", ""),
                              red=bool(args.apply))
                    elif seen.get("state") == "ticket_canceled":
                        enter(report, row, "ticket_canceled", issue, pr, slug, seen.get("note", ""),
                              red=bool(args.apply))
                    else:
                        enter(report, row, "ticket_canceled", issue, pr, slug,
                              seen.get("note", ""), red=bool(args.apply))
                    state[issue] = row
                    continue      # not closed: climbing it would spend a rung on dead work
            # A HELD TICKET'S CAP MAY STILL BE RECORDED when its clear failed.
            # The hold owns the wait: no rung and no model call while the
            # blocker is open.
            if row.get("held") and (row.get("decision") or {}).get("kind") == "BLOCKED-ON":
                ev = event_for(issue, row, t, slug, live_fleet)
                if not ev:
                    d = row.get("decision") or {}
                    wait = (f"held on {d.get('target')}: waiting for it to close, a touched file to change on main, "
                            "its description to change, or the model config to change")
                    say(f"{issue}: {wait}; its cap is still recorded, so no rung is spent")
                    # The blocker bounds this wait, not the rework state's tries.
                    enter(report, row, "waits_for_rework", issue, pr, slug, wait,
                          wait=True, own_used=0,
                          actor=str(d.get("target") or "the blocker"))
                    state[issue] = row
                    continue
                # THE HOLD ENDS HERE AS IN release(), which a recorded cap never reaches. Its decide try at this head made
                # the hold that just ended; kept used, the ticket stood "decide used its tries" on every run (PR 2006 round 1).
                say(f"{issue}: re-entered on {ev}; its cap is still recorded, so the ladder decides again")
                if args.apply:
                    ledger(["clear-flag", issue, HOLD_FLAG])
                    row["held"], row["reentered_on"] = False, ev
                    (row.get("states") or {}).pop(cap_states._key(slug, pr, cap_states._head(pr), "decide_due"), None)
                    state[issue] = row
            # A DISPUTE SETTLES BEFORE THE UNREAD-HEAD REVIEW, AND BEFORE ANY
            # RUNG, BOTH UNDER THE RUN'S LIMIT. A false claim gives its round
            # back, so the head is unread below. A true or unsettled claim is
            # handled here and stops the run without a rung; the judge review
            # has already run inside settle.
            if (_new_dispute_open(row, slug, pr)
                    and not cap_states.tries_left(row, "dispute_open", slug, pr)):
                out = f"{issue}: the dispute used its tries at this head; the PR stays open, {NO_RUNG}"
                enter(report, row, "dispute_open", issue, pr, slug, out, red=True)
                state[issue] = row
                continue
            limit_reached = args.apply and done + review_starts >= args.limit
            step_apply = args.apply and not limit_reached
            seen_starts = getattr(_SIDE_LOCAL, "starts", 0)
            done += 1 if step_apply else 0     # held while its review runs
            row["_defer_enter"] = True
            dispute = settle_dispute(issue, pr, slug, row, step_apply, tgts, report, state)
            row.pop("_defer_enter", None)
            done -= 1 if step_apply else 0
            review_starts += getattr(_SIDE_LOCAL, "starts", 0) - seen_starts
            if dispute:
                if limit_reached:
                    over_limit_review(issue, row, pr, slug)
                    enter(report, row, "over_limit", issue, pr, slug,
                          "the next run (limit)", wait=True)
                    row.pop("_judge_pending", None)
                    continue
                fresh = bool(row.pop("_dispute_fresh", False))
                state[issue] = row
                if not fresh:
                    say(dispute)
                    judge_pending = row.pop("_judge_pending", None)
                    if judge_pending:
                        enter(report, row, "judge_due", issue, pr, slug,
                              judge_pending["note"], own_used=judge_pending["own_used"],
                              red=judge_pending["red"], decision="JUDGE",
                              wait=judge_pending["wait"])
                    else:
                        enter(report, row, "dispute_open", issue, pr, slug, dispute)
                    state[issue] = row
                    continue
                judge_pending = row.pop("_judge_pending", None)
                if judge_pending:
                    enter(report, row, "judge_due", issue, pr, slug,
                          judge_pending["note"], own_used=judge_pending["own_used"],
                          red=judge_pending["red"], decision="JUDGE",
                          wait=judge_pending["wait"])
                    state[issue] = row
                if args.apply and done + review_starts >= args.limit:
                    over_limit_review(issue, row, pr, slug)
                    enter(report, row, "over_limit", issue, pr, slug,
                          "the next run (limit)", wait=True)
                    continue
                # Charged before the read: it gives the turn away, and the next ticket asks for the limit.
                review_starts += 1 if args.apply else 0
                read = unread_head_review(issue, pr, slug, row, state, int(row.get("rung", 0) or 0) + 1,
                                          sigs, args.apply, tgts, report)
                out = read or dispute + f"; the head was read again or its reads are used, {NO_RUNG}"
                if read:
                    enter(report, row, "unread_head", issue, pr, slug, out, own_used=0, decision="READ",
                          red="the cap stays" in out)
                else:
                    enter(report, row, "dispute_open", issue, pr, slug, out)
                state[issue] = row
                say(out)
                continue
            judge_pending = row.pop("_judge_pending", None)
            if judge_pending:
                enter(report, row, "judge_due", issue, pr, slug,
                      judge_pending["note"], own_used=judge_pending["own_used"],
                      red=judge_pending["red"], decision="JUDGE",
                      wait=judge_pending["wait"])
                state[issue] = row
            # An approved-then-moved PR skips the refusal wait while delta tries
            # (including the final exhausted report) remain, so climb() reaches
            # delta_review(). The unread head itself is climb()'s matter (ASK-7786).
            approved_delta = bool(
                pr and sigs and all(s.startswith("approvedmoved:") for s in sigs)
                and f"{slug}#{pr['number']}" not in (row.get("delta_reviewed") or {})
                and (cap_states.tries_left(row, "approved_then_moved", slug, pr)
                     or cap_states.tries_used(row, "approved_then_moved", slug, pr)
                     == int(cap_states.state_row("approved_then_moved").get("tries") or 0)))
            refusal = None if approved_delta else review_refusal(REVIEWS, slug, pr)
            # A refusal that names THIS ladder is its turn, not a wait: the reviewer
            # writes that actor for every refusal it makes, so waiting on it parked
            # each capped PR with a reworked head for good. The unread-head review or
            # the climb below writes the raise that retires the record.
            if refusal and str(refusal.get("next_actor") or "").strip() != "cap-ladder.py":
                note = (f"the reviewer refused this head: {refusal.get('reason')}; "
                        f"next actor {refusal.get('next_actor') or 'the named actor'}")
                enter(report, row, "review_refused", issue, pr, slug, note,
                      actor=refusal.get("next_actor") or "the actor the refusal record names",
                      wait=True)
                state[issue] = row
                continue
            running = running_ci_checks(pr.get("statusCheckRollup")) if pr else []
            if running:
                head = str(pr.get("headRefOid") or "")
                say(f"{issue}: PR #{pr['number']}: a CI check is still running at {head}; "
                    "no rung is spent, the ladder looks again at its next run")
                enter(report, row, "ci_running", issue, pr, slug,
                      f"CI at {head}: {', '.join(running[:3])}", wait=True)
                state[issue] = row
                continue
            if issue in fleet_checks:
                out = fleet_hold(issue, fleet_targets.get(issue, ""), fleet_checks[issue],
                                 t, pr, slug, state, sigs, args.apply, report)
                row = state.get(issue) or row
                enter(report, row, "fleet_refusal", issue, pr, slug, out,
                      red=("retries" in out or "not filed" in out), wait=True)
                state[issue] = row
                say(out)
                continue
            if done + review_starts >= args.limit:
                over_limit_review(issue, row, pr, slug)
                enter(report, row, "over_limit", issue, pr, slug,
                      "the next run (limit)", wait=True)
                continue
            state[issue] = row
            before_climb = len(report)
            done += 1      # held while it runs: the next ticket asks for the limit during its review
            out = climb(issue, sigs, t, pr, slug, state, args.apply, tgts, report,
                        force_rung=4 if force_finish else 0)
            done -= 1
            say(out)
            # Rows of tickets whose reviews ran beside this one lie in the same slice.
            mine = [x for x in report[before_climb:] if x.get("issue") == issue]
            for _row in mine:
                _row["_effect_planned"] = True
            # --limit bounds RCA spend; a step-0 release spends none, so it takes
            # no slot and is not counted as climbed (PR #893 round 3, minor 5).
            done += 0 if NO_RUNG in out else 1
            # ASK-7791: planned = a cap that passed every hold above and reached
            # climb(). 135 of 200 runs said "N capped, 0 climbed" with exit 0; while
            # every cap is held that is right (planned 0), but a climb that returns
            # "could not" / "the cap stays" was counted climbed and read healthy.
            effect_planned += 1
            effect_failed += 1 if (CLIMB_FAILED.search(out)
                                   or any(r.get("exhausted") for r in mine)) else 0
        SideBySide().run(order, one)
        if args.issue:
            # One ticket only: the held sweep, the founder asks and the scheduled
            # report belong to the scheduled run, and a one-issue report would
            # overwrite its rows.
            if args.apply:
                write_state(state)
            say(f"run complete for {args.issue}: {len(caps) - len(dead)} capped, {done} climbed{'' if args.apply else ' (dry)'}"
                + (f", {len(dead)} closed" if dead else ""))
            # A RED ROW IS EXIT 1 (PR #899 round 1, finding 5): there is no report
            # file here, so the caller's `|| WARN` is the only place it shows.
            return 1 if any(r.get("red") for r in report) else 0
        # THE step0:already-built CONSUMER (hold-label-consumers.json, PR #903
        # round 5, major 1): ready() refuses the label forever, so something
        # must re-check it. A ticket step 0 no longer stops loses the label.
        # Silent when none is labelled: a quiet night prints nothing new
        # (held_stays_quiet in test_cap_ladder.py pins that).
        labelled = step0_labelled()
        if labelled and paused:
            labelled = [row for row in labelled if project_slug.get(
                (ticket(row["id"]) or {}).get("project", "")) not in paused]
        if labelled:
            for line in step0().sweep(labelled, LEDGER + [str(ATTEMPTS)], SYNC, args.apply):
                say(line)
            say(f"step 0 sweep: {len(labelled)} ticket(s) labelled {STEP0_LABEL}")
        if dead:
            say(f"{len(dead)} closed ticket(s) skipped, not capped: Done or Canceled with no open PR, "
                f"their attempts-ledger rows still match ({', '.join(dead[:8])}{' ...' if len(dead) > 8 else ''})")
        for line in arm_retry_sweep(state, listed, tgts, args.apply, report):
            say(line)
        # THE HELD TICKETS: no event, no run, one line naming what it waits on.
        for issue, row in sorted(state.items()):
            # A release keeps its ask open on purpose: the question is still real
            # until the ticket re-caps (and dedupes to the same id, lifecycle 4) or
            # dies, and sweep_dead_asks below ends it then.
            # A RELEASED ROW IS STILL READ FOR ITS END (PR #687 round 4, minor). It
            # stays while the ticket lives, because its rung counts the next cap,
            # and it was never dropped once the ticket closed.
            if issue in caps or not (row.get("held") or row.get("reentered_on")):
                continue
            t = ticket(issue)
            if t is None:
                continue
            if t.get("state_type") in DEAD_TYPES:
                state.pop(issue, None)      # its ask ends in sweep_dead_asks
                continue
            if not row.get("held"):
                continue
            d = row.get("decision") or {}
            slug = project_slug.get(t.get("project", "")) or (tgts[0]["slug"] if tgts else "")
            if slug in paused or issue in resting:
                continue
            # UNREADABLE IS NOT OWNERLESS (PR #662 round 4, minor). ticket() is None on a
            # failed read and owned_open(None) is False, so the row went red as "lost its
            # owner" and named linear-owner-sweep.py for a fault it cannot fix. A failed
            # read is read again at the next run, like every other read here.
            bt = ticket(d.get("target", "")) if d.get("target_kind") == "ticket" else None
            red = bt is not None and not owned_open(bt)
            ev = event_for(issue, row, t, slug, live_fleet)
            if ev and _reviewed_only(slug, tgts):
                say(f"{issue}: {ev}, but no worker enters {slug}; it stays held until that has a dispatch row")
                continue
            if ev:
                # release() opens a PR and requeues: a live lane waits it out (ASK-4395).
                held_by = lane_hold(issue)
                if held_by:
                    say(f"{issue}: {ev}, but {held_by}; it re-enters at the first run after the lane ends")
                    report.append({"issue": issue, "rung": row.get("rung"), "decision": "BLOCKED-ON",
                                   "waiting_on": held_by})
                    continue
                say(release(issue, row, t, slug, ev, args.apply))
                continue
            wait = (f"held on {d.get('target')}: waiting for it to close, a touched file to change on main, "
                    "its description to change, or the model config to change")
            say(f"{issue}: {wait}" + ("; RED: the blocker has no owner" if red else ""))
            report.append({"issue": issue, "rung": row.get("rung"), "decision": "BLOCKED-ON",
                           "waiting_on": wait, "red": red,
                           "note": "the blocker lost its owner, so it is a dead end" if red else ""})
        moot = sweep_dead_asks(args.apply)
        blockers: dict = {}
        for row in state.values():
            d = row.get("decision") or {}
            if row.get("held") and d.get("target_kind") == "ticket":
                blockers[d["target"]] = blockers.get(d["target"], 0) + 1
        for report_row in report:
            if report_row.pop("_effect_planned", False):
                continue
            if report_row.get("exhausted") and report_row.get("state") != "judge_due":
                effect_planned += 1
                effect_failed += 1
        if args.apply:
            write_state(state)
            write_json(BLOCKERS, blockers)
            write_json(REPORT, {"at": now().isoformat(), "rows": report})
            _job_effect().record("com.kipi.cap-ladder", effect_planned,
                                 effect_planned - effect_failed, effect_failed)
    say(notify_new_asks(args.apply, alert=True))
    say(f"run complete: {len(caps) - len(dead)} capped, {done} climbed, "
        f"{sum(1 for r in state.values() if r.get('held'))} held, "
        f"{moot} ask{'' if moot == 1 else 's'} resolved as moot{'' if args.apply else ' (dry)'}")
    return 0      # the job ran; a failed cap is failed=N in the receipt above, fleet-health-daily.py reads both (ASK-7791)


if __name__ == "__main__":
    sys.exit(main())
