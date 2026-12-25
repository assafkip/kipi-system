#!/usr/bin/env python3
"""cap-ladder.py: the one consumer of every cap in the fleet (ASK-3824).

WHY THIS FILE EXISTS
--------------------
Every cap in the loop ended in a page and a parked state that nothing read:

    converge.sh       3 rounds, record-capout, "Parked -- until you clear it"
    pr-review-agent   3 review rounds, PENDING status, "needs a human decision"
    linear-worker.sh  3 attempts, "Human action needed", skipped every tick
    linear-worker.sh  2 rebase rounds, conflict_paged, "needs a human"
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
  rung 4+ decide    NO TIMED RETRY. The RCA agent records exactly one decision:
                      SPLIT       sub-tickets filed (owner:sana, same project, a
                                  DoR each); the parent closes Done, "split into".
                      CLOSE       Canceled with the RCA path as the reason.
                      BLOCKED-ON  an open owned ticket, an open fleet PR, or
                                  FOUNDER-DECISION (spend, access, outside reach).
                    A BLOCKED-ON answer that names anything else is refused and
                    the agent is asked again for SPLIT or CLOSE only; two invalid
                    answers in a row default to SPLIT on the RCA's own findings.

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

HOW "CONTINUE" IS MADE REAL, AND WHY A NEW PR
---------------------------------------------
A review-capped PR gets no more reviews (its round count is review records on
disk, which nothing may delete), and a fresh pick of a ticket with no open PR
cuts its tree from origin/main with `worktree add -B`, so the old branch would be
reset and the push refused. So the ladder closes the capped PR (branch kept,
never --delete-branch) and opens a NEW PR on the same branch. The worker then
bases its tree on origin/<branch> and runs a rework round whose prompt reads the
Linear comments, where the RCA was posted.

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


def _load_merge_survival():
    # ASK-7786: the cap rate has ONE counter, merge-survival.py's weekly report, so the
    # number this ladder acts on is the number the report prints. Loaded at import by
    # explicit path, like linear_registry above, so a missing file fails here, loudly.
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("merge_survival_for_ladder", HERE / "merge-survival.py")
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    return _mod


merge_survival = _load_merge_survival()

MAX_ATTEMPTS = 3                      # linear-worker.sh MAX_ATTEMPTS
# ASK-7786. The SPLIT rung filed 28 child tickets in its life and delivered 0
# (rca-ask6627-prs-never-converge-2026-12-09.md, root cause #4). When the review cap
# fires on fewer than 1 in 10 merged PRs over the last CAP_RATE_WEEKS, a cap is the
# exception, not the loop: rung 4+ routes the ticket back through rescope (an RCA, the
# needs-scope label, a DoR rewrite, the work continues) and never splits it. At or
# above the line, and when the rate cannot be read, the ladder is unchanged.
SPLIT_OFF_BELOW = 0.10                # ASK-7786: capped PRs / merged PRs
CAP_RATE_WEEKS = 4
MIN_VERDICT_COVERAGE = 0.8             # ASK-7792: below this, a low cap rate is unreadable
FLEET_MIN_TICKETS = 3                 # rung 0: distinct tickets on one refusing check
FLEET_WINDOW_HOURS = 24
RUNG_NAMES = {1: "rca", 2: "runner", 3: "rescope"}
RUNNER_FLAG = "ladder_runner_codex"   # read by linear-worker.sh ladder_runner_for
JOB = "cap-ladder.py (com.kipi.cap-ladder, every 2h)"
LANE_PREFIX = "sana/"


def env_path(name: str, default: Path) -> Path:
    return Path(os.environ.get(name) or default)


STATE = env_path("CAP_LADDER_STATE", HOME / ".local/state/kipi/cap-ladder/state.json")
ATTEMPTS = env_path("CAP_LADDER_ATTEMPTS", HOME / ".config/kipi/linear-worker-attempts.json")
REVIEWS = env_path("CAP_LADDER_REVIEWS", HOME / ".config/kipi/pr-reviews")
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
PS = cmd("CAP_LADDER_PS", ["ps", "-Ao", "pid=,args="])

# Every path this script writes, every outside writer it calls, and the live
# lanes dir it reads (KIPI_LANES_DIR, PR #732 round 1 minor: a test that missed
# it read the founder's real markers). Under pytest main() refuses unless ALL
# are redirected (PR #687 review, minor 4).
LIVE_VARS = ("CAP_LADDER_STATE", "CAP_LADDER_STATUS", "CAP_LADDER_REPORT", "CAP_LADDER_BLOCKERS",
              "CAP_LADDER_ATTEMPTS", "CAP_LADDER_LINEAR_LOG", "CAP_LADDER_GH", "CAP_LADDER_SYNC",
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


def targets() -> list:
    """[{slug, project}] for the repos the dispatcher enters.

    The same opt-in set as kipi-dispatch.sh fleet_candidates: the home row, plus
    registry and overlay rows with dispatch.enabled true. A row switched off
    (chief, 2026-11-08) is left out, so the ladder never enters a repo the
    dispatcher would not.
    """
    raw = os.environ.get("CAP_LADDER_TARGETS")
    if raw:
        return json.loads(raw)
    out, seen = [], set()
    reg_path = HERE.parent.parent.parent / "instance-registry.json"
    rows = []
    try:
        reg = json.loads(reg_path.read_text())
        sk = reg.get("skeleton") or {}
        out.append({"slug": slug_of(sk.get("remote", "")), "project": linear_registry.linear_project(sk),
                    "path": str(HERE.parent.parent.parent)})
        rows += reg.get("instances") or []
    except (OSError, ValueError):
        pass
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
    return final


def open_prs(slug: str) -> list:
    rc, out = run(GH + ["pr", "list", "-R", slug, "--state", "open", "--limit", "200", "--json",
                        "number,headRefName,headRefOid,title,baseRefName,url,mergeable,isDraft,statusCheckRollup,autoMergeRequest,body"])
    if rc != 0:
        say(f"WARN gh could not list open PRs in {slug}; its caps wait for the next run")
        return []
    try:
        return json.loads(out or "[]")
    except ValueError:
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
    issue = issue_of_branch(branch)
    if issue:
        return issue
    # ONE id only (PR #913 round 1, finding 3): "revert the ASK-456 fix for
    # ASK-123" names two tickets, and guessing one closes the wrong PR.
    ids = {n for n in re.findall(r"\bASK-(\d+)\b", title or "", re.I)}
    return f"ASK-{ids.pop()}" if len(ids) == 1 else ""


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
REVIEW_MAX_ROUNDS = 3                 # pr-review-agent.sh MAX_ROUNDS default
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


def _approved_waits():
    import importlib.util
    spec = importlib.util.spec_from_file_location("approved_waits_ladder", str(HERE / "approved_waits.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def waits_on_github(slug: str, pr: dict | None) -> str:
    """"PR #N waits on GitHub: ..." for a PR approved at its CURRENT head, or "" (ASK-3866).

    The scar: kipi-system #1304, approved on its head with auto-merge armed at 19:13Z
    on 2026-12-21, was closed 12 minutes later while CI ran, and its ticket rebuilt
    twice. Every close in this file (rungs 1-3, SPLIT, CLOSE, BLOCKED-ON, a closed
    ticket's PR) is reached from main() after this check, so one check covers them.
    """
    if not pr:
        return ""
    aw = _approved_waits()
    line = aw.waits_on(review_record(REVIEWS, slug, pr["number"]), pr.get("headRefOid") or "",
                       pr.get("mergeable") or "UNKNOWN", aw.ci_word(pr.get("statusCheckRollup")),
                       draft=bool(pr.get("isDraft")), rollup=pr.get("statusCheckRollup") or [],
                       auto_merge=pr.get("autoMergeRequest"))
    return f"PR #{pr['number']} {aw.kept_word(line)}: {line}" if line else ""


def review_sigs(slug: str, pr_number, reviews: Path, head: str | None) -> list:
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
    approved = rec.get("verdict") in APPROVES
    if head is not None and approved and (marked or last_round):
        if rec.get("head_sha") == head:
            return []
        return [f"approvedmoved:{slug}#{pr_number}@{head}"]
    if marked or (last_round and not approved):
        return [f"reviewcap:{slug}#{pr_number}"]
    return []


def cap_sigs(e: dict, slug: str = "", pr_number=None, reviews: Path = REVIEWS, head: str | None = None) -> list:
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
        out += review_sigs(slug, pr_number, reviews, head)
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
                        pr["number"] if pr else None, head=pr.get("headRefOid", "") if pr else None)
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
    sigs = cap_sigs(e, slug, number, Path(state_dir) / "pr-reviews", head=head)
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
            "project{id name} labels{nodes{name}}}}", {"id": issue})
        i = data.get("issue") or {}
        return {"state_type": (i.get("state") or {}).get("type", ""),
                "labels": [n["name"] for n in (i.get("labels") or {}).get("nodes") or []],
                "project": (i.get("project") or {}).get("name") or "", "title": i.get("title") or "",
                "desc_hash": hashlib.sha256((i.get("description") or "").encode()).hexdigest()[:16],
                "text": f"{i.get('title') or ''}\n\n{i.get('description') or ''}",
                "uuid": i.get("id"), "team_id": (i.get("team") or {}).get("id"),
                "project_id": (i.get("project") or {}).get("id")}
    except Exception as exc:  # noqa: BLE001 - one unreadable ticket must not stop the run
        say(f"WARN could not read {issue} from Linear ({str(exc)[:120]}); it waits for the next run")
        return None


def step0_labelled() -> list | None:
    """Open tickets carrying step0:already-built, as {id, text}; None when
    Linear cannot be read (the sweep then says so and changes nothing)."""
    fixture = os.environ.get("CAP_LADDER_LINEAR_FIXTURE")
    try:
        if fixture:
            rows = (json.loads(Path(fixture).read_text()) or {}).items()
            return [{"id": k, "text": f"{v.get('title') or ''}\n\n{v.get('description') or ''}"}
                    for k, v in rows if STEP0_LABEL in (v.get("labels") or [])
                    and v.get("state_type") in OPEN_TYPES]
        out, cur = [], None
        while True:
            d = _sync().graphql(
                "query($l:String!,$c:String){issues(first:100,after:$c,filter:{labels:{name:{eq:$l}},"
                "state:{type:{nin:[\"completed\",\"canceled\"]}}}){nodes{identifier title description}"
                " pageInfo{hasNextPage endCursor}}}", {"l": STEP0_LABEL, "c": cur})["issues"]
            out += [{"id": n["identifier"], "text": f"{n.get('title') or ''}\n\n{n.get('description') or ''}"}
                    for n in d["nodes"]]
            if not d["pageInfo"]["hasNextPage"]:
                return out
            cur = d["pageInfo"]["endCursor"]
    except Exception as exc:  # noqa: BLE001 - the sweep must not stop the ladder
        say(f"WARN step 0 sweep could not read the {STEP0_LABEL} tickets ({str(exc)[:120]}); next run retries")
        return None


def owned_open(t: dict | None) -> bool:
    return bool(t) and t.get("state_type") in OPEN_TYPES and any(
        l.startswith("owner:") for l in t.get("labels") or [])


def lin(op: str, **kw):
    """create -> new identifier; state / relate -> True. Seam: CAP_LADDER_LINEAR_LOG."""
    log = os.environ.get("CAP_LADDER_LINEAR_LOG")
    if log:
        # CAP_LADDER_LINEAR_FAIL=state: Linear answers success:false (test seam).
        if op in os.environ.get("CAP_LADDER_LINEAR_FAIL", "").split(","):
            return "" if op == "create" else False
        with open(log, "a") as fh:
            fh.write(json.dumps(dict(op=op, **kw)) + "\n")
        return f"ASK-9{sum(1 for _ in open(log)):03d}" if op == "create" else True
    g = _sync().graphql
    if op == "create":
        p = ticket(kw["parent"]) or {}
        ids = []
        for name in kw.get("labels") or []:
            lab = g('query($n:String!){issueLabels(filter:{name:{eq:$n}}){nodes{id}}}', {"n": name})
            ids += [n["id"] for n in lab["issueLabels"]["nodes"]][:1]
        try:
            kw["description"] = _exec_ticket_gate().ensure(
                kw["title"], kw["description"], defect=True,
                check_hint="the capped PR merges or closes, and cap-ladder.py stops listing it.")
        except ValueError as exc:  # PlanTicketRefused: the create-failed path below
            # PR #1093 round 1: uncaught, a plan-shaped split title (the parent's
            # title + "(split after cap)") escaped this job's failure handling.
            print(f"cap-ladder: not filed: {exc}", file=sys.stderr)
            return ""
        inp = {"teamId": p.get("team_id"), "title": kw["title"], "description": kw["description"],
               "parentId": p.get("uuid"), "labelIds": ids}
        if p.get("project_id"):
            inp["projectId"] = p["project_id"]
        res = g("mutation($i:IssueCreateInput!){issueCreate(input:$i){success issue{identifier}}}", {"i": inp})
        return ((res.get("issueCreate") or {}).get("issue") or {}).get("identifier") or ""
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
    table = "\n".join(l for l in table.splitlines() if _not_mine(l, chain))
    # ONLY WRITERS COUNT (PR #903 round 1, Codex P1): a bare "--issue ASK-n"
    # also matched a read-only `ticket_step0.py --issue ASK-n` and the
    # drafter, so a concurrent check held the same-tick cancel.
    # pr-owner.py starts the reviewer as `bash kipi review <n> ... --issue ASK-n`
    # (PR #903 round 4, minor 2): a writer too, and it was missing here.
    pats = [rf"(converge\.sh|cap-ladder\.py|linear-worker\.sh|\bkipi\s+review)\b[^\n]*?--issue\s+{issue}(\s|$)"]
    if pr:
        pats.append(rf"pr-review-agent\.sh\s+{pr['number']}(\s|$)")
    return any(re.search(p, table, re.M) for p in pats)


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


def clear_caps(issue: str) -> None:
    for op in (["clear-capout", issue], ["clear-flag", issue, "count"],
               ["clear-flag", issue, "stuck_paged"], ["clear-conflict", issue]):
        ledger(op)


# --- GitHub ---------------------------------------------------------------------

def close_pr(slug: str, pr: dict, note: str) -> bool:
    """Close with the branch kept. NEVER --delete-branch: the branch is the resume point."""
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


def pr_diff_on_main(slug: str, pr: dict) -> bool:
    """True when every file the PR touches is byte-identical on main (blob shas), so the PR adds nothing.

    Content, not ancestry: a squash merge leaves the branch ahead of main forever, so an
    ancestor test calls a merged PR unmerged. A fault or a file list too large to compare reads
    as False: an unsure ladder climbs the PR rather than closing work that may not have landed.
    """
    head = pr.get("headRefOid") or pr.get("headRefName", "")
    rc, ahead = run(GH + ["api", f"repos/{slug}/compare/main...{pr.get('headRefName', '')}", "--jq", ".ahead_by"])
    if rc == 0 and ahead.strip() == "0":
        return True
    files = branch_files(slug, pr.get("headRefName", ""))
    if not files or len(files) > 100:
        return False
    for f in files:
        a, b = _blob(slug, f, "main"), _blob(slug, f, head)
        if a is None or b is None or a != b:
            return False
    return True


def closed_ticket_pr(issue: str, t: dict, pr: dict, slug: str, apply: bool, report: list, rung: int = 0) -> str:
    """An OPEN capped PR whose ticket is closed (ASK-7106). "closed", "retry" or "climb".

    "retry" is a close that did not happen (dry run, or gh failed): the caller must neither
    climb the PR nor stamp it handled, so the next run looks again (PR #1230 round 1).

    Never a silent skip. The ladder CLOSES the PR (branch kept, reopen to undo) when
      - its diff is already on main (the ticket's Done is true, the PR is dead weight), or
      - the ticket is canceled or duplicate: the work was killed on purpose, and resuming it
        without a ruling is wrong, or
      - the ticket is completed, the diff is not on main and the ladder has climbed three
        rungs: rung 4 files sub-tickets, flips the ticket's state and records a founder ask,
        all of which assume a live ticket (PR #1230 round 2, reproduced).
    Otherwise (completed, work not landed, rungs 1 to 3) it climbs like any capped PR.
    """
    st = t.get("state_type")
    n = pr["number"]
    if slug and pr_diff_on_main(slug, pr):
        why = f"{issue} is {st} in Linear and this PR's diff is already on main; superseded"
    elif st != "completed":
        why = f"{issue} is {st} in Linear (the work was killed on purpose) and the PR's work is not on main; the ladder does not resume it"
    elif rung >= 3:
        why = (f"{issue} is {st} in Linear, the PR's work is not on main, and the ladder spent {rung} rungs on it; "
               "rung 4 assumes a live ticket")
    else:
        say(f"{issue}: PR #{n} is open and capped but {issue} is {st} in Linear; the PR is the unit of "
            "work, so it is climbed anyway")
        return "climb"
    if not apply:
        say(f"[dry] {issue}: would close PR #{n}: {why}")
        return "retry"
    if close_pr(slug, pr, f"Closed by {JOB}: {why}. Branch kept. Reopen this PR to undo."):
        say(f"{issue}: closed PR #{n}: {why}")
        report.append({"issue": issue, "rung": rung, "decision": "CLOSE-CLOSED-TICKET", "pr": n, "note": why})
        return "closed"
    report.append({"issue": issue, "rung": rung, "decision": "RETRY", "red": True, "pr": n})
    say(f"{issue}: {why}, but the close failed; PR #{n} stays and the next run retries")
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

DECISION_RE = re.compile(r"^\s*DECISION:\s*(SPLIT|CLOSE|BLOCKED-ON)\b[ \t]*(.*)$", re.M)
SUB_RE = re.compile(r"^\s*SUBTICKET:\s*(.+?)\s*::\s*(.+?)\s*$", re.M)

# ONE PLACE FOR MARKDOWN (ASK-6025). claude-fable-5-2 bolds its labels. Widening
# DECISION_RE alone (PR #958 round 2) left SUB_RE bare, so a bold SPLIT parsed,
# lost its four named sub-tickets, filed one invented one and completed the
# parent. Every parser reads the answer only after this pass, so the regexes stay
# plain. It strips line-leading quote/heading/list markers, emphasis at a label,
# at a value's ends and around " :: ", and on the DECISION line around each word
# (its value is keywords, ids and URLs). It never touches the middle of a value,
# so a title naming __init__.py keeps it.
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
            if name == "SUBTICKET" and "::" in value:
                title, outcome = value.split("::", 1)
                # The label's closer sits before :: or at the line end, never both.
                t_run = open_run if title.strip().endswith(open_run or "\0") else ""
                value = "%s :: %s" % (_peel(title, t_run), _peel(outcome, "" if t_run else open_run))
            else:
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
        if m.group(1) not in {t["slug"] for t in tgts}:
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
    """One validated decision, or None when Fable answered nothing at all."""
    def ask(attempt: int, _refused: list) -> tuple[str, str]:
        # Normalized ONCE, here: parse, SUB_RE and section() in apply_decision all
        # read this text (d["text"]), so no parser handles markdown itself.
        path, text = rca(issue, kind, why, pr, slug, decide="any" if attempt == 1 else "split-close")
        return path, normalize_answer(text)

    def parse(text: str, attempt: int) -> tuple[dict | None, str]:
        m = last_decision(text)
        d = m.group(1) if m else ""
        if d in ("SPLIT", "CLOSE"):
            return {"kind": d}, ""
        if d == "BLOCKED-ON" and attempt == 2:
            return None, "BLOCKED-ON again, when only SPLIT or CLOSE was asked"
        if d == "BLOCKED-ON":
            bkind, no = check_blocker(m.group(2), tgts)
            if not no:
                return {"kind": d, "target": m.group(2).strip(), "target_kind": bkind}, ""
            return None, no
        return None, "no DECISION line"

    # Two invalid answers in a row: SPLIT on the RCA's own findings.
    return validated_decision(
        ask, parse, issue, "SPLIT or CLOSE",
        lambda path, text, refused: {"kind": "SPLIT", "rca": path, "text": text,
                                     "refused": refused, "defaulted": True})


CLOSE_FLAG = "close_reason_posted"
PR_UNCLOSED = "RED: the cancel landed but the PR did not close"


def split_dor(issue: str, outcome: str, check: str, rca_ref: str, branch: str, r: int) -> str:
    """The DoR a SPLIT files. Its Files line says UNKNOWN on purpose (ASK-7125).

    It used to read "start from branch sana/ask-NNNN and the RCA's NEXT section",
    and parallel_eligibility.dor_files() mined `sana/ask-NNNN` out of that as a
    DECLARED path -- a span overlapping no real file, so the dispatcher ruled the
    ticket parallel against everything and two lanes could edit one file. The
    backfill could not repair it either: it reads as already readable.

    A split's paths genuinely are not known yet; the next step is the worker's
    recon from the parent's branch. `unknown` is the word both readers already
    honour: dor_files returns None (sequential) and dor-files-backfill.py leaves
    the ticket alone instead of guessing. The branch still rides in the line, for
    the human and the worker who need it.
    """
    return (f"Split from {issue} by {JOB}, rung {r}. RCA: {rca_ref}.\n\n"
            f"## Definition of Ready\n\n* **Outcome:** {outcome}\n"
            f"* **Files:** unknown until recon; start from branch {branch} and the "
            f"RCA's NEXT section.\n"
            f"* **Check:** {check}\n"
            f"* **Not doing:** anything outside this outcome.\n")


def other_open_prs(issue: str, slug: str, pr: dict | None) -> list | None:
    """The ticket's open PRs besides this one, in every target repo. None = GitHub did not say."""
    mine, found = (slug, (pr or {}).get("number")), []
    for repo in sorted({t["slug"] for t in targets()}):
        rc, out = run(GH + ["pr", "list", "-R", repo, "--state", "open", "--limit", "200",
                            "--json", "number,headRefName,title"])
        try:
            rows = json.loads(out or "[]") if rc == 0 else None
        except ValueError:
            rows = None
        if rows is None:
            return None
        found += [f"{repo}#{p['number']}" for p in rows if (repo, p["number"]) != mine
                  and issue_of_pr(p.get("headRefName", ""), p.get("title", "")) == issue]
    return found


def apply_decision(issue: str, d: dict, t: dict, pr: dict | None, slug: str, r: int, row: dict) -> str:
    branch = f"{LANE_PREFIX}{issue.lower()}"
    rca_ref = d.get("rca") or "none"
    if d["kind"] == "SPLIT":
        # A TICKET WITH ANOTHER OPEN PR IS NOT DONE (ASK-7786). On 2026-12-24 a split set
        # ASK-7444 to completed for one PR, and the worker then closed its PR #1638 as
        # finished work. Asked before the first write, so an unread answer changes nothing.
        others = other_open_prs(issue, slug, pr)
        if others is None:
            return f"{issue}: SPLIT could not read the ticket's open PRs; the cap stays and the next run retries"
    if d["kind"] == "SPLIT" and pr:
        close_pr(slug, pr, f"Closed by {JOB}: {issue} {d['kind']} on cap ladder rung {r}. "
                           f"Branch {pr['headRefName']} is kept. RCA: {rca_ref}.")
    if d["kind"] == "SPLIT":
        subs = SUB_RE.findall(d.get("text") or "")
        if not subs:
            nxt = section(d.get("text", ""), "NEXT") or "Resume the work the parent's RCA names."
            subs = [(f"{t.get('title') or issue} (split after cap)", nxt)]
        made = []
        for title, outcome in subs[:5]:
            dor = split_dor(
                issue, outcome,
                section(d.get("text", ""), "REFUTE") or "the parent RCA REFUTE line",
                rca_ref, branch, r)
            # needs-triage: an unattended filer marks its output (ASK-882,
            # linear-filer-label-lint.py). The DoR makes it workable anyway.
            ident = lin("create", parent=issue, title=title[:200], description=dor,
                        labels=["owner:sana", "needs-triage"])
            if ident:
                made.append(ident)
        if not made:
            return f"{issue}: SPLIT filed no sub-ticket; the cap stays and the next run retries"
        stays = f" The ticket stays open: {', '.join(others)} still open." if others else ""
        if not others:
            lin("state", issue=issue, type="completed")
        run(SYNC + ["progress", issue, f"**Split into {', '.join(made)}** by {JOB} after rung {r}. "
                    f"RCA: {rca_ref}.{stays}" + (" (Defaulted to SPLIT after two refused decisions.)" if d.get("defaulted") else ""),
                    "--agent", "sana"])
        clear_caps(issue)
        return f"{issue}: SPLIT into {', '.join(made)}{'.' if stays else ''}{stays}"
    if d["kind"] == "CLOSE":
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
        if rc == 0:
            prc, out = run(SYNC + ["progress", issue,
                                   f"**Canceled by {JOB}** after rung {r}: wrong premise or obsolete "
                                   f"work. Reason: RCA {rca_ref}. Reopen to undo.", "--agent", "sana"])
            if prc != 0:
                ledger(["clear-flag", issue, CLOSE_FLAG])
                return f"{issue}: CLOSE could not post its reason ({out[-120:]}); nothing canceled, the next run retries"
        if not lin("state", issue=issue, type="canceled"):
            return f"{issue}: CLOSE posted its reason but the cancel failed; the cap stays and the next run retries"
        # A PR THAT WOULD NOT CLOSE IS RED, NOT SILENT (PR #899 round 1, finding
        # 4). The ticket is canceled, so no later run revisits it; pr-owner.py
        # closes a canceled ticket's PR (close-comment), and the report says so.
        unclosed = bool(pr) and not close_pr(
            slug, pr, f"Closed by {JOB}: {issue} CLOSE on cap ladder rung {r}. "
                      f"Branch {pr['headRefName']} is kept. RCA: {rca_ref}.")
        ledger(["clear-flag", issue, CLOSE_FLAG])
        clear_caps(issue)
        if unclosed:
            return (f"{issue}: CLOSE (Canceled, RCA {rca_ref}); {PR_UNCLOSED} #{pr['number']}. pr-owner.py "
                    f"owns it next: it closes a canceled ticket's PR, but merges one already approved and green")
        return f"{issue}: CLOSE (Canceled, RCA {rca_ref})"
    # BLOCKED-ON. The hold goes on FIRST: if it does not land, nothing is cleared,
    # so the cap record still keeps the worker off and the next run retries.
    if not ledger(["claim-flag", issue, HOLD_FLAG]):
        return f"{issue}: BLOCKED-ON could not set the hold; the cap stays and the next run retries"
    target = d["target"]
    if d["target_kind"] == "ticket":
        lin("relate", blocker=target, blocked=issue)
    if d["target_kind"] == "founder":
        d["ask_id"] = status_add(issue, "founder-decision", target.split(":", 1)[1].strip(), rca_ref)
    if pr:
        close_pr(slug, pr, f"Closed by {JOB}: {issue} is BLOCKED-ON {target}. Branch "
                           f"{pr['headRefName']} is kept; the ladder reopens work from it when the blocker moves.")
    clear_caps(issue)
    row["snapshot"] = {"desc_hash": t.get("desc_hash"), "model_fp": model_fp(), "main_sha": main_sha(slug),
                       "files": sorted(set(branch_files(slug, branch)) | set(PATH_RE.findall(d.get("text") or "")))}
    row["held"] = True
    run(SYNC + ["progress", issue, f"**BLOCKED-ON {target}** (cap ladder rung {r}). Held by {JOB}: it "
                f"re-enters when the blocker closes, a file it touched or its RCA names changes on main, "
                f"its description changes, or the worker's model config changes. RCA: {rca_ref}.",
                "--agent", "sana"])
    return f"{issue}: BLOCKED-ON {target} (held)"


def event_for(issue: str, row: dict, t: dict, slug: str, fleet_groups: dict | None = None) -> str:
    """The event that releases a held ticket, or "".

    `fleet_groups` is this run's fleet_refusal_groups(), or None when the worker
    log was not read (then no fleet-refusal hold is released on its account).
    """
    d, snap = row.get("decision") or {}, row.get("snapshot") or {}
    target = d.get("target", "")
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


def split_gate(slug: str, pr: dict | None) -> tuple:
    """(rate or None, note). None means unmeasured, and the usual rung runs (ASK-7786).

    Read-only: one gh list of merged PRs through this job's GH seam, and the reviewer's
    records in REVIEWS. An unreadable source is named in the note, never read as 0.
    ASK-7792: a rate measured on under 0.8 verdict coverage is unreadable too, so the
    usual rung stays on instead of trusting a low rate built on missing reviews.
    """
    if not slug:
        return None, "cap rate not measured (this cap names no repo); the usual rung"
    end = now()
    start = end - timedelta(weeks=CAP_RATE_WEEKS)
    try:
        prs = merge_survival.load_prs("", "", start, 1000, None,   # every base: PR #1324 r1
                                      gh=GH, slug=slug)
        caps = merge_survival.load_caps(str(REVIEWS), slug, review_cap_rounds())
        verdicts = merge_survival.load_verdicts(str(REVIEWS), slug)
    except merge_survival.SourceError as e:
        return None, f"cap rate COULD NOT READ ({str(e)[:160]}); the usual rung"
    c = merge_survival.cap_rate(prs, caps, start, end, verdicts)
    if c["rate"] is None:
        return None, f"cap rate n/a (0 PRs merged in {slug} in {CAP_RATE_WEEKS} weeks); the usual rung"
    coverage = "n/a" if c["coverage"] is None else f"{c['coverage'] * 100:.0f}%"
    note = (f"cap rate {len(c['capped'])}/{c['merged']} in {slug} over {CAP_RATE_WEEKS} weeks; "
            f"verdict coverage {c['reviewed']}/{c['merged']} ({coverage})")
    if c["coverage"] is None or c["coverage"] < MIN_VERDICT_COVERAGE:
        return None, note + f", under {MIN_VERDICT_COVERAGE:.0%}: rate unreadable; the usual rung"
    return c["rate"], note


def next_step_line(r: int, routed: bool = False) -> str:
    if routed:
        return (f"If this caps again, {JOB} reads the cap rate again: below 1 in 10 it routes to rescope "
                "again, at or above it takes one recorded decision (SPLIT, CLOSE or BLOCKED-ON), "
                "never a timed retry.")
    if r < 3:
        return f"If this caps again, {JOB} takes rung {r + 1} ({rung_name(r + 1)}) at its next run."
    return (f"If this caps again, {JOB} takes rung 4: one recorded decision (SPLIT, CLOSE or BLOCKED-ON "
            "an owned blocker), never a timed retry.")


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
            p = subprocess.Popen(argv, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env)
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
    """The 20 h memory counts unless a delta review died AND this cap set can still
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
    """The one writer of the 20 h handled memory that main() reads before climb().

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
    """The head the 20 h handled memory was written for; "" when nothing records one.

    A ROW FROM BEFORE handled_head (ASK-7814). Every row in state.json on 2026-12-22 at
    06:30Z was written before PR #1422 stored handled_head, so a new commit on any of
    them waited out the full 20 h. For such a row the head comes from what the row was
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
    row = state.get(issue) or {}
    r = int(row.get("rung", 0))
    if not apply:
        return (f"[dry] {issue}: would hold BLOCKED-ON one {check} fleet ticket, "
                f"{NO_RUNG}")
    if not target:
        report.append({"issue": issue, "rung": r, "decision": "BLOCKED-ON", "red": True,
                       "note": f"the {check} refusal is fleet-wide but its one ticket was not filed"})
        return f"{issue}: the {check} refusal is fleet-wide; its fleet ticket was not filed, {NO_RUNG}"
    d = {"kind": "BLOCKED-ON", "target": target, "target_kind": "ticket",
         "rca": "fleet-refusal"}
    out = apply_decision(issue, d, t, pr, slug, r, row)
    if "retries" in out:
        report.append({"issue": issue, "rung": r, "decision": "BLOCKED-ON", "red": True, "note": out})
        return out
    mark_handled(state, issue, row, sigs, rung=r,
                 decision={"kind": "BLOCKED-ON", "target": target, "target_kind": "ticket",
                           "fleet_check": check})
    report.append({"issue": issue, "rung": r, "decision": "BLOCKED-ON",
                   "waiting_on": f"the {check} fleet ticket {target} to close"})
    return f"{issue}: rung 0 (fleet-refusal) {out}"


def delta_review(issue: str, sigs: list, pr: dict, slug: str, row: dict, state: dict,
                 apply: bool, tgts: list, report: list) -> str | None:
    """The approved-then-moved rung (ASK-5788): ONE review of the delta since the
    approval, the cap raised by exactly one round for it. None means this PR
    already had its delta review, so climb() takes the normal rung instead.

    Founder rule 11 (iteration-speed.md): after round 1 a review reads only the
    delta, so the reviewer's own delta mode is the whole review here. Nothing
    overrides the cap by hand any more: PR #892 needed KIPI_REVIEW_MAX_ROUNDS=4.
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
        # caller every time still ends at the normal rung after DELTA_TRIES.
        row.get("delta_reviewed", {}).pop(key, None)
        (row.get("delta_inflight") or {}).pop(key, None)
        fails = int((row.get("delta_failed") or {}).get(key, 0)) + 1
        row.setdefault("delta_failed", {})[key] = fails
        if fails >= DELTA_TRIES:
            row.setdefault("delta_reviewed", {})[key] = {"head": pr.get("headRefOid", ""), "at": now().isoformat(),
                                                         "rc": "died"}
            write_state(state)
            return None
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
    rec = review_record(REVIEWS, slug, pr["number"])
    raise_one_round(slug, pr["number"])
    env = dict(os.environ, KIPI_FLEET_API_KEYS="0")   # reviews bill the plan (ASK-4857)
    # ASK-6247 / PR #1210: this used to stamp "handled" and spend the one shot HERE,
    # before the run. A caller's 165 s timeout killed the ladder mid-review and the
    # PR then waited 20 h for a review that never finished. Now only an in-flight
    # marker is written before the run (no hold, no spent shot); a run that dies
    # leaves the marker, and delta_died() reads it as a failed try on the next run.
    # The hold and the spent shot are written after the run returns, below.
    row.setdefault("delta_inflight", {})[key] = {"head": pr.get("headRefOid", ""), "at": now().isoformat()}
    state[issue] = row
    write_state(state)
    log = STATE.parent / "reviews" / f"{slug.replace('/', '_')}-pr-{pr['number']}-delta.log"
    rc = run_logged(REVIEWER + [str(pr["number"]), "--repo", path, "--issue", issue, "--post"], log, env)
    row["delta_inflight"].pop(key, None)
    row.setdefault("delta_reviewed", {})[key] = {"head": pr.get("headRefOid", ""), "at": now().isoformat(), "rc": rc}
    fails = int((row.get("delta_failed") or {}).get(key, 0)) + (1 if rc != 0 else 0)
    if rc == 0 or fails >= DELTA_TRIES:
        mark_handled(state, issue, row, sigs)       # the step finished: now it may hold
    else:
        state[issue] = row
    if rc != 0 and fails < DELTA_TRIES:
        # pr-review-agent.sh exits 0 on every review it ran, approve or not, so
        # any other rc is a review that never ran (PR #913 round 1, finding 2:
        # rc 127 from a launchd PATH with no claude; round 2: its exit-1 paths).
        # The shot stays unspent for DELTA_TRIES runs, with no hold (a review that
        # never ran is not handled); after that the PR takes the normal rung.
        row["delta_reviewed"].pop(key)
        row.setdefault("delta_failed", {})[key] = fails
    if rc != 0:
        report.append({"issue": issue, "rung": row.get("rung", 0), "decision": "DELTA", "red": True,
                       "note": f"delta review exited {rc}; log {log}"})
    armed = ""
    if rc == 0:
        armed = arm_if_approved(issue, pr, slug, path, log, row["delta_reviewed"][key], report)
        write_state(state)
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
    if got.get("verdict") not in APPROVES or not head or got.get("head_sha") != head:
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


def review_successor(issue: str, slug: str, new_pr: str, tgts: list, report: list, r: int) -> str:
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
    rc = run_logged(REVIEWER + [num, "--repo", path, "--issue", issue, "--post"], log,
                    dict(os.environ, KIPI_FLEET_API_KEYS="0"))   # reviews bill the plan (ASK-4857)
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
    write_json(dst, dict(got, pr=new, carried_from=old))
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
    other = bool(sec_rec.get("verdict")) and sec_rec.get("reviewed_by") != prim_rec.get("reviewed_by")
    return held and not other


def _second_seat_once(slug: str, new: int, head: str, prim: Path, issue: str, tgts: list) -> str:
    """#1385's shape: one approval held, the second seat refused at its cap, no verdict.

    The approval is restored at the same sha by the same reviewer (the demotion kept it in
    primary_verdict), the codex engine gets the ladder's one raise for this PR, and the seat
    runs once now on a different model's seat. risk_promote / risk_demote in that run write
    the outcome. carry_second_seat on the record is written first, so it never runs twice.
    """
    d = _record_at(prim, head)
    if d.get("primary_verdict") not in APPROVALS:
        return ""
    path = next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")
    if not path:
        return f"no checkout path for {slug}; the second seat did not run"
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("CAP_LADDER_REVIEWER"):
        return "REFUSED under pytest: CAP_LADDER_REVIEWER not redirected (live reviewer)"
    seat = _seat_for(str(d.get("reviewed_by") or ""))
    restored = {k: v for k, v in d.items() if k not in ("verdict_from", "demoted_at")}
    restored.update(verdict=d["primary_verdict"], stated=d["primary_verdict"], derived=d["primary_verdict"],
                    review=d.get("primary_review") or d.get("review"), carry_second_seat=seat)
    write_json(prim, restored)
    _rounds_mod().write_raise(str(REVIEWS / "codex"), slug, str(new), now().isoformat(),
                              str(STATE.parent / "raises.jsonl"))
    log = STATE.parent / "reviews" / f"{slug.replace('/', '_')}-pr-{new}-second-seat.log"
    rc = run_logged(REVIEWER + [str(new), "--engine", "codex", "--repo", path, "--issue", issue, "--post"],
                    log, dict(os.environ, KIPI_FLEET_API_KEYS="0", KIPI_ROUTE_SEAT=seat))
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


def _high_risk(slug: str, n: int) -> bool:
    """review-tier.py's own classes on the PR's files; a failed read is not HIGH (nothing runs)."""
    rc, out = run(GH + ["pr", "diff", str(n), "-R", slug, "--name-only"])
    if rc != 0 or not (out or "").strip():
        return False
    import importlib.util
    spec = importlib.util.spec_from_file_location("review_tier_sweep", str(HERE / "review-tier.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return bool(mod.risk_classes([x for x in out.splitlines() if x.strip()]))


SEAT_MAX_STARTS = 2   # review-risk-lib.sh MAX_STARTS: the two-start rule this sweep is bounded by


def risk_sweep(listed: list, tgts: list, apply: bool) -> list:
    """Every open fleet PR whose gate is held at its head while its second seat is dead or refused.

    THE CONSUMER OF A HELD HEAD (ASK-7787). The risk hold's only other evaluator was a run of the
    reviewer at that head, and none was scheduled: PR 1428 (seat REQUEST CHANGES under a later
    primary APPROVE at 2616012f) read "waits on GitHub" every run, PR 1427 (seat refused at its cap,
    approval demoted at 1b494733) cost a rung, and PR 1416 merged only because a lane ran the
    reviewer by hand. So every run, for each such head, this runs the reviewer ONCE with
    --gate-only: no model call, it posts the head's recorded approval through the one status
    writer, whose risk hold restarts a dead seat (the lib's two-start rule) or makes a seat's
    refusal stand. A no-verdict demotion is restored first, the way _second_seat_once does, only
    while the seat has a start left. Keyed on the gating status not being success: gh's rollup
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
        # waiting on CI is not this sweep's (review-redrive.py and the reviewer own it).
        if not st and not demoted and not _high_risk(slug, int(n)):
            continue
        starts = st.get("starts") if type(st.get("starts")) is int else (SEAT_MAX_STARTS if st else 0)
        issue = issue_of_pr(pr.get("headRefName", ""), pr.get("title", "")) or f"PR #{n}"
        if _seat_alive(st.get("pid")):
            out.append(f"{issue}: PR #{n} held at {head[:10]}: second seat pid {st.get('pid')} still running; "
                       "its verdict decides, this sweep looks again next run")
            continue
        if demoted and starts >= SEAT_MAX_STARTS:
            continue          # the seat spent both starts here: the ladder's rungs own this cap
        if demoted and _seat_answered(REVIEWS / "codex" / f"{key}__pr-{n}.verdict.json", head):
            continue          # the seat answered here: no restore (the kick's own rule, see _seat_answered)
        path = next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")
        what = ("restore the held approval and re-run the gate" if demoted else "re-run the gate")
        if not apply:
            out.append(f"[dry] {issue}: PR #{n} held at {head[:10]}, seat start {starts} of "
                       f"{SEAT_MAX_STARTS} and not running: would {what} (--gate-only, no model call)")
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
        out.append(f"{issue}: PR #{n} held at {head[:10]}, seat start {starts} of {SEAT_MAX_STARTS} and not "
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


# A RUNG BUYS ONE REVIEW OF THE NEXT HEAD (ASK-7787). With no successor PR, the commit a
# rung asked for lands on the kept PR (its raise was written at the rung) or, when the PR
# was closed first (the worker's WIP release), on a PR the worker opens at the new head.
# That PR inherits the work's round count (ASK-6627) and is capped on arrival with no
# raise. Without this the ladder read that arrival cap as the next rung, with no review.
# One raise per PR per rung, verified against raises.jsonl, never at a head a closed PR
# on the branch already had.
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


# NO STEP ON A COMMIT NOBODY READ (ASK-7786). The cap counts rounds, not commits. On
# 2026-12-23 PRs 1535 and 1580 lost an Opus approval to a reviewer with no tools, fixed its
# finding, and stood capped at a head no reviewer had seen; PRs 1482 and 1489 were closed at
# one. So before a step the ladder buys ONE review of an unread head, in the same run.
# THE BOUND: a refused read is followed by the step it was bought for, so pushing again
# costs the PR a rung each time; and a branch gets UNREAD_READS landed reads in all, keyed
# by branch, so a new PR number brings no new ones. A review that does not land is a failed
# try; the DELTA_TRIES-th takes the step with no read, so an outage costs one rung and not
# the reads after it. The last read is kept for rung 4 and above, where a step can close.
# THE CLOSE: an unread head there is spared ONCE per branch (routed to rescope, or left open
# when it moved during the decision). The next closing step is taken, read or not. With no
# limit here a branch with its reads used was rescoped for ever (PR #1613 round 2). An
# approved head shares that pass: a review cap never climbs there, but a worker cap does.
UNREAD_READS = 4                      # landed ladder reads per branch: one before each of rungs 1 to 4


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
            if rec.get("verdict") and had_tools(rec) is not False:
                out.append(rec)
    return out


def head_read(slug: str, head: str) -> bool:
    """True when a reviewer with tools gave a verdict on this sha, under any PR number."""
    return any(r.get("head_sha") == head for r in _verdict_records(slug))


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


def unread_head_review(issue: str, pr: dict, slug: str, row: dict, state: dict, r: int, sigs: list,
                     apply: bool, tgts: list, report: list) -> str:
    """One review of a head no reviewer with tools has read, before rung r. "" = take the step."""
    n, head = int(pr["number"]), pr["headRefOid"]
    key = read_key(slug, pr)
    seen = dict((row.get("unread_reads") or {}).get(key) or {"landed": 0, "fails": 0})
    path = next((t.get("path") for t in tgts if t.get("slug") == slug and t.get("path")), "")
    if not path or seen["landed"] >= (UNREAD_READS if r >= 4 else UNREAD_READS - 1):
        return ""
    # delta_review() just spent its DELTA_TRIES at this very head: that was the try.
    delta = f"{slug}#{n}"
    if (int((row.get("delta_failed") or {}).get(delta, 0)) >= DELTA_TRIES
            and ((row.get("delta_reviewed") or {}).get(delta) or {}).get("head") == head):
        return ""

    def out_of_tries() -> bool:
        if seen["fails"] < DELTA_TRIES:
            return False
        seen["fails"] = 0            # the next rung's head may be read again
        return True

    if out_of_tries():               # the last try was killed
        row["unread_reads"][key] = seen
        return ""

    def red(note: str) -> str:
        report.append({"issue": issue, "rung": r - 1, "decision": "READ", "red": True, "note": note})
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
    rc = run_logged(REVIEWER + [str(n), "--repo", path, "--issue", issue, "--post"], log,
                    dict(os.environ, KIPI_FLEET_API_KEYS="0"))   # reviews bill the plan (ASK-4857)
    pr["headRefOid"] = live_head(slug, n) or head     # a push during the review
    heads = {head, pr["headRefOid"]}
    if not any(head_read(slug, h) for h in heads):
        out = red(f"the review of its unread head {head[:10]} could not finish (rc {rc}, log {log})")
        return "" if out_of_tries() else out
    seen.update(landed=seen["landed"] + 1, fails=0)
    write_state(state)
    rec = review_record(REVIEWS, slug, n)
    if rec.get("verdict") not in APPROVES or rec.get("head_sha") not in heads:
        return ""
    # arm_retry_sweep() finds a PR whose arm did not take by this key (ASK-6802).
    ent = {"head": pr["headRefOid"], "at": now().isoformat(), "rc": rc}
    row.setdefault("delta_reviewed", {})[delta] = ent
    armed = arm_if_approved(issue, pr, slug, path, log, ent, report)
    mark_handled(state, issue, row, sigs, handled_head=rec["head_sha"])
    write_state(state)
    return f"{issue}: PR #{n}: its unread head {head[:10]} was reviewed once and approved{armed}; no step taken"


def climb(issue: str, sigs: list, t: dict, pr: dict | None, slug: str, state: dict,
          apply: bool, tgts: list, report: list) -> str:
    row = state.get(issue) or {}
    if pr and sigs and all(s.startswith("approvedmoved:") for s in sigs):
        if apply:
            prune_died(row, keep=f"{slug}#{pr['number']}")
        out = delta_review(issue, sigs, pr, slug, row, state, apply, tgts, report)
        if out is not None:
            return out
        # Its one delta review is spent: a second move after it is a cap like any other.
        sigs = [f"reviewcap:{slug}#{pr['number']}"]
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
        return out
    if head and successor and last.get("head") == head and not attempted:
        report.append({"issue": issue, "rung": row.get("rung", 0),
                       "waiting_on": f"rework on {head[:10]} (rung {last.get('rung')} was taken at this head)"})
        return (f"{issue}: waiting on rework: PR #{pr['number']} is still at {head[:10]}, the head rung "
                f"{last.get('rung')} was taken on; the requeued worker run or pr-owner.py moves it, {NO_RUNG}")
    if apply:
        prune_died(row)     # the normal rung is taken: a died delta key is not retried, so it must not void the hold
    r = int(row.get("rung", 0)) + 1
    unread = bool(head) and not head_read(slug, head)
    if unread:
        out = unread_head_review(issue, pr, slug, row, state, r, sigs, apply, tgts, report)
        if out:
            return out
        head = pr["headRefOid"]
        unread = not head_read(slug, head)
        if unread and not spared(row, slug, pr):
            row.pop("pending_close", None)     # a close decided at another head
    kind = sigs[0].split(":", 1)[0]
    why = f"{kind} cap ({', '.join(s.split(':', 1)[0] for s in sigs)})"
    if r == 1 or step0_capout(read_ledger().get(issue) or {}):
        d0 = rung_zero(issue, t, apply)
        if d0 and d0["kind"] == "RELEASE":
            return release_step0(issue, apply, d0["why"])
        if d0 and d0["kind"] == "HOLD":
            return (f"{issue}: held by its {STEP0_LABEL} label, {NO_RUNG}; removing the label "
                    "lets rung 1 run")
        if d0:
            if not apply:
                return f"[dry] {issue}: rung 0 would label it {STEP0_LABEL}, already built: {', '.join(d0['cites'])}; {NO_RUNG}"
            # The step-0 check takes up to KIPI_STEP0_TIMEOUT; a lane that started
            # meanwhile wins, as at every other rung (PR #899 round 1, finding 3).
            late = late_lane(issue, int(row.get("rung", 0)), report, during="the step-0 check")
            if late:
                return late
            ok, note = step0().label_stop(issue, d0["res"], LEDGER + [str(ATTEMPTS)], SYNC)
            if not ok:
                out = f"{issue}: rung 0 {note}; the next run retries"
                report.append({"issue": issue, "rung": 0, "decision": "LABEL", "red": True, "note": out})
                return out
            # The label is the stop now, so a capout step 0 wrote itself is
            # released: two stops on one ticket would need two undos.
            if step0_capout(read_ledger().get(issue) or {}):
                ledger(["clear-capout", issue])
            report.append({"issue": issue, "rung": 0, "decision": "LABEL", "cites": d0["cites"]})
            return f"{issue}: rung 0 {note}; nothing canceled, {NO_RUNG}, the label holds it"
    # ASK-7786: rung 4+ under a low cap rate is routed through rescope, never split.
    # A CLOSE already decided and pending is finished as decided, never re-routed.
    act, gate = r, ""
    rec = review_record(REVIEWS, slug, pr["number"]) if pr else {}
    approved = bool(head) and rec.get("head_sha") == head and rec.get("verdict") in APPROVES
    if r >= 4 and not row.get("pending_close"):
        rate, gate = split_gate(slug, pr)
        if rate is not None and rate < SPLIT_OFF_BELOW:
            act = 3
            gate += f", below 1 in 10 (ASK-7786): SPLIT off, routed to rescope"
        elif (unread or approved) and not spared(row, slug, pr):
            act = 3
            gate += (f"; {head[:10]} " + ("is approved" if approved else "was read by no reviewer with tools")
                     + f", so no closing step this once on {pr['headRefName']}: routed to rescope")
    sparing = act == 3 and r >= 4 and (unread or approved)
    name = f"{rung_name(act)}, routed" if act != r else rung_name(r)
    if not apply:
        return f"[dry] {issue}: would take rung {r} ({name}) on its {why}" + (f"; {gate}" if gate else "")
    if gate:
        say(f"{issue}: rung {r}: {gate}")

    if act >= 4:
        # A CLOSE THAT FAILED IS RETRIED AS DECIDED (PR #903 round 1, Codex P2).
        # Its reason may already be posted; a fresh decide() could answer SPLIT
        # or BLOCKED-ON under a cancel comment, and spend another model run.
        d = row.get("pending_close") or decide(issue, kind, why, pr, slug, tgts)
        if d is None:
            report.append({"issue": issue, "rung": r, "decision": None, "red": True,
                           "note": "capped with no decision record: Fable produced no RCA; retried next run"})
            return f"{issue}: rung {r}: no decision record (RED in the report); the cap stays"
        late = late_lane(issue, r - 1, report)
        if late:
            return late
        # The decision run takes minutes: a commit pushed meanwhile is unread, so it is spared once.
        at = live_head(slug, pr["number"]) if pr and not spared(row, slug, pr) else head
        if at != head:
            if at:
                spare(row, slug, pr)
                state[issue] = row
            note = f"PR #{pr['number']} is not at {head[:10]} any more, or GitHub could not say"
            report.append({"issue": issue, "rung": r, "decision": d["kind"], "red": True, "note": note})
            return f"{issue}: rung {r}: {note}; the cap stays, {JOB} reads the new head at its next run"
        out = apply_decision(issue, d, t, pr, slug, r, row)
        if "retries" in out:
            if d["kind"] == "CLOSE":
                row["pending_close"] = d
                state[issue] = row
            report.append({"issue": issue, "rung": r, "decision": d["kind"], "red": True, "note": out})
            return out
        row.pop("pending_close", None)
        mark_handled(state, issue, row, sigs, rung=r,
                     decision={k: v for k, v in d.items() if k != "text"})
        return out

    gate_line = gate_note(slug, pr)    # read before the rung moves anything
    rca_path, _ = rca(issue, kind, why, pr, slug)
    late = late_lane(issue, r - 1, report)
    if late:
        return late
    if sparing:
        spare(row, slug, pr)
    ledger(["claim-flag" if act == 2 else "clear-flag", issue, RUNNER_FLAG])
    if act == 3:
        run(SYNC + ["label", issue, "needs-scope"])
    # Continue: an OPEN PR on sana/<id> whenever that branch holds commits. A PR
    # that cannot be opened stops the rung before the clears, so the cap record
    # survives and the next run retries it. A title-mapped PR (issue_of_pr)
    # continues on its own branch: sana/<id> does not exist for it.
    # The PR's own spelling (PR #913 round 2, finding 1): git branch names are
    # case-sensitive, so sana/ASK-N must not be reopened as sana/ask-n.
    lane = f"{LANE_PREFIX}{issue.lower()}"
    branch = pr["headRefName"] if pr and (title_mapped(pr) or is_lane_branch(pr["headRefName"], issue)) else lane
    body = (f"{issue}, cap ladder rung {r} ({name}). RCA: {rca_path or 'none produced'}. "
            f"Read the RCA comment on {issue} first: its STOP section names the approach that looped.")
    new_pr, kept_pr = "", None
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
        ok, new_pr = open_from_branch(slug, branch, t.get("title") or issue, body)
        if not ok:
            report.append({"issue": issue, "rung": r, "decision": "RETRY", "red": True})   # PR #928 r2
            mark_handled(state, issue, row, sigs)
            return f"{issue}: rung {r} could not open a PR from {branch}; the cap stays, a run after 20h retries"
    clear_caps(issue)
    # A SUFFIX LANE IS NOT THE WORKER'S (PR #982 round 1, major 2). linear-worker.sh
    # works sana/<id> only and finds its PR with --head sana/<id>, so a requeue
    # would start a fresh attempt beside the successor and leave it orphaned.
    # The opener runs the reviewer instead, once, as delta_review() does.
    # No successor (the branch held nothing ahead of main) is nothing to review:
    # the ticket is requeued like a bare lane, or it would sit with no PR and no
    # attempt, so it could never cap again (PR #982 round 2, finding B).
    suffix = bool(pr) and bool(new_pr or kept_pr) and not title_mapped(pr) and branch.lower() != lane
    # A kept PR at its old head is not re-reviewed: the reviewer would reuse the same record.
    reviewed = (review_successor(issue, slug, new_pr, tgts, report, r) if new_pr else
                f"none at {head[:10]}, the head already reviewed; the next commit gets the ladder round"
                ) if suffix else ""
    if not suffix:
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
               if suffix else "")
            + ("The next attempt runs on the other runner (Codex). " if act == 2 else "")
            + ("The Definition of Ready is rewritten by linear-dor-drafter.py in this run. " if act == 3 else "")
            + (f"{gate}. " if act != r else "") + next_step_line(r, routed=act != r))
    run(SYNC + ["progress", issue, note, "--agent", "sana"])
    # The state is written LAST: a run that dies above leaves the rung unspent.
    mark_handled(state, issue, row, sigs, rung=r, handled_head=head)
    row["history"] = (row.get("history") or [])[-20:] + [{"rung": r, "at": now().isoformat(), "sigs": sigs,
                                                          "rca": rca_path, "new_pr": new_pr, "head": head,
                                                          "pr": kept_pr, "branch": branch}]
    state[issue] = row
    return (f"{issue}: rung {r} ({name}) taken on its {why}" + (f", new PR {new_pr}" if new_pr else "")
            + (f", PR #{kept_pr} continues at {head[:10]} (no new PR)" if kept_pr else "")
            + ("" if new_pr or kept_pr else ", no new PR")
            + gate_line)


def release(issue: str, row: dict, t: dict, slug: str, ev: str, apply: bool) -> str:
    if not apply:
        return f"[dry] {issue}: would re-enter on {ev}"
    branch = f"{LANE_PREFIX}{issue.lower()}"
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


def main(argv=None) -> int:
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
    ap.add_argument("--issue", metavar="ISSUE",
                    help="run this same loop, with every guard, for one capped issue now")
    ap.add_argument("--fixture", nargs="?", const="", metavar="WORKER_LOG",
                     help="fixture run: read caps from the worker log's refusals "
                          "(default CAP_LADDER_WORKER_LOG), then apply rung 0")
    args = ap.parse_args(argv)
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

    tgts = targets()
    project_slug = {t["project"]: t["slug"] for t in tgts if t.get("project")}
    prs_by_issue, slug_by_pr = {}, {}
    listed = [(tg["slug"], pr) for tg in tgts for pr in open_prs(tg["slug"])]
    for line in carry_sweep(listed, tgts, args.apply):
        say(line)
    for line in risk_sweep(listed, tgts, args.apply):
        say(line)
    # BRANCH FIRST, TITLE SECOND (PR #913 round 1, finding 3): a newer PR whose
    # title mentions ASK-1 must never shadow ASK-1's own sana/ask-1 PR.
    # WHICH LANE PR IS THE ISSUE'S (PR #982 rounds 1-2). Rungs act on sana/<id>-<suffix>
    # PRs now, and ladder_owns() claims a capped one, so the pick must never leave
    # a claimed PR unseen (round 2, finding A: a suffix PR with its own review cap
    # sat behind an uncapped bare-lane PR, owned by the ladder and moved by no one).
    # Order: a PR holding a cap OF ITS OWN, then the bare lane (the worker's), then
    # a suffix lane, then a title-mapped PR. gh's list order never decides (round 1, 3).
    ledger_now = read_ledger()

    def rank(slug: str, pr: dict) -> int:
        b = pr.get("headRefName", "")
        if title_mapped(pr):
            return 4
        issue = issue_of_branch(b)
        sigs = cap_sigs(ledger_now.get(issue) or {}, slug, pr["number"], head=pr.get("headRefOid", ""))
        own = any(x.startswith(PR_CAP_KINDS) for x in sigs)
        bare = b.lower() == f"{LANE_PREFIX}{issue.lower()}"
        return (0 if bare else 1) if own else (2 if bare else 3)

    for want in (0, 1, 2, 3, 4):
        for slug, pr in listed:
            if rank(slug, pr) != want:
                continue
            issue = issue_of_pr(pr.get("headRefName", ""), pr.get("title", ""))
            if issue and issue not in prs_by_issue:
                prs_by_issue[issue] = pr
                slug_by_pr[(issue, pr["number"])] = slug

    caps = find_caps(ledger_now, prs_by_issue, slug_by_pr)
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
    fleet_groups = fleet_refusal_groups(refusal_causes, tests=refusal_tests)
    # None = the log was not read: then no fleet hold is released on its account.
    # (PR #1381 review, minor: an existing file that fails to read is unread too.)
    live_fleet = fleet_groups if refusal_tests is not None else None
    active = {check: issues for check, issues in fleet_groups.items()
              if any(issue in caps for issue in issues)}
    fleet_checks = {issue: check for check, issues in active.items() for issue in issues}
    group_targets = {}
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
        dead: list = []
        effect_planned = effect_failed = 0
        order = sorted(caps, key=lambda issue: (
            slug_by_pr.get((issue, prs_by_issue[issue]["number"]), "") not in FIRST_SLUGS
            if prs_by_issue.get(issue) else True, issue))

        def one(only: str) -> None:
          # ASK-7786: ten spaces on purpose, so the body below and its continue
          # stay at twelve exactly as PR 1508 will rewrite them.
          nonlocal done, effect_planned, effect_failed
          for issue in (only,):
            sigs = sorted(caps[issue])
            row = state.get(issue) or {}
            # HANDLED IS A 20-HOUR MEMORY, NOT A FOREVER SKIP: a signature still
            # here a night later means a clear failed, and acting again recovers it.
            # A MOVED HEAD IS NEW WORK, NOT THE SAME CAP (ASK-7787): since the ladder keeps
            # the PR, its cap signature no longer changes with a new PR number. #1399 got a
            # fix commit 13 minutes after its new-head round and waited 20 h on this memory.
            cur = prs_by_issue.get(issue)
            moved = head_moved(row, cur, slug_by_pr.get((issue, cur["number"])) if cur else "")
            if (hold_applies(row, sigs) and set(sigs) <= set(row.get("handled") or []) and row.get("last_at")
                    and not moved
                    and now() - datetime.fromisoformat(row["last_at"]) < timedelta(hours=20)):
                if args.issue:   # the one-issue run says why it did nothing (PR #928 review, minor 3)
                    say(f"{issue}: handled at {row['last_at']}; this cap waits 20h from then")
                continue
            t = ticket(issue)
            if t is None:
                continue
            pr = prs_by_issue.get(issue)
            if t.get("state_type") in DEAD_TYPES:
                if not pr:
                    # A CLOSED TICKET IS NOT A CAP (ASK-7774): its attempts-ledger row
                    # still matches cap_sigs, and 18 of the "21 capped" on 2026-12-21
                    # were Done or Canceled tickets skipped here with no line.
                    state.pop(issue, None)      # its ask, if any, ends in sweep_dead_asks
                    dead.append(issue)
                    continue
            slug = slug_by_pr.get((issue, pr["number"])) if pr else project_slug.get(t.get("project", ""))
            if not slug:
                say(f"{issue}: project {t.get('project') or '(none)'} has no dispatch target; "
                    "the router tickets (ASK-3959, ASK-3958) own that, the ladder waits")
                report.append({"issue": issue, "rung": row.get("rung", 0), "waiting_on": "routing (ASK-3959, ASK-3958)"})
                continue
            # A LIVE LANE IS NOT CLIMBED (ASK-4395), and it is checked before the
            # limit, so it spends no rung and no slot. See lane_hold.
            held_by = lane_hold(issue)
            if held_by:
                say(f"{issue}: {held_by}; the rung is not spent, the ladder looks again at its next run")
                report.append({"issue": issue, "rung": row.get("rung", 0), "waiting_on": held_by})
                continue
            if live(issue, pr):
                say(f"{issue}: a run is live on it; the ladder looks again at its next run (every 2h)")
                continue
            # APPROVED AT ITS HEAD IS NOT CAPPED WORK (ASK-3866). Before the closed-ticket
            # path on purpose: a canceled or Done ticket does not outrank an approval of
            # the PR's own head, and pr-owner.py already merges an approved, green PR
            # whatever its ticket says. No rung is spent and nothing is stamped, so the
            # next run reads it again: CI red, a moved head or a conflict climbs as today.
            kept = waits_on_github(slug, pr)
            if kept:
                say(f"{issue}: {kept}; no rung is spent, the ladder looks again at its next run")
                report.append({"issue": issue, "rung": row.get("rung", 0), "waiting_on": kept})
                continue
            if pr and t.get("state_type") in DEAD_TYPES:
                # THE PR IS THE UNIT OF WORK, NOT THE TICKET (ASK-7106). This was a silent
                # `continue`: PR #1225 sat open and capped under ASK-6627, which the GitHub-Linear
                # link had already closed, and the 08:25Z run said "20 capped, 0 climbed" with no
                # line for it. After lane_hold and live on purpose: a close is a write to a PR a
                # live lane may be merging (PR #1230 round 1).
                verdict = closed_ticket_pr(issue, t, pr, slug, args.apply, report, int(row.get("rung", 0)))
                if verdict == "closed":
                    state.pop(issue, None)
                    continue
                if verdict == "retry":
                    continue      # superseded, not closed: climbing it would spend a rung on dead work
            if issue in fleet_checks:
                out = fleet_hold(issue, fleet_targets.get(issue, ""), fleet_checks[issue],
                                 t, pr, slug, state, sigs, args.apply, report)
                say(out)
                continue
            if done >= args.limit:
                say(f"{issue}: over the limit of {args.limit}; it climbs at the next run")
                report.append({"issue": issue, "rung": row.get("rung", 0), "waiting_on": "the next run (limit)"})
                continue
            done += 1      # held while it runs: the next ticket asks for the limit during its review
            out = climb(issue, sigs, t, pr, slug, state, args.apply, tgts, report)
            done -= 1
            say(out)
            # --limit bounds RCA spend; a step-0 release spends none, so it takes
            # no slot and is not counted as climbed (PR #893 round 3, minor 5).
            done += 0 if NO_RUNG in out else 1
            # ASK-7791: planned = a cap that passed every hold above and reached
            # climb(). 135 of 200 runs said "N capped, 0 climbed" with exit 0; while
            # every cap is held that is right (planned 0), but a climb that returns
            # "could not" / "the cap stays" was counted climbed and read healthy.
            effect_planned += 1
            effect_failed += 1 if CLIMB_FAILED.search(out) else 0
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
            # UNREADABLE IS NOT OWNERLESS (PR #662 round 4, minor). ticket() is None on a
            # failed read and owned_open(None) is False, so the row went red as "lost its
            # owner" and named linear-owner-sweep.py for a fault it cannot fix. A failed
            # read is read again at the next run, like every other read here.
            bt = ticket(d.get("target", "")) if d.get("target_kind") == "ticket" else None
            red = bt is not None and not owned_open(bt)
            ev = event_for(issue, row, t, slug, live_fleet)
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
    return 0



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
    sys.exit(main())
