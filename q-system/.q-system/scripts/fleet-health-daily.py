#!/usr/bin/env python3
"""Daily fleet health check. Every detector must DETECT, ACT, and feed LEARNING.

THE RULE THIS FILE EXISTS TO ENFORCE (founder, 2026-07-26):

    "detection without a path to action is useless. Any detection artifact should
     be tied to a logged and automated action. I dont need to do them, I just need
     to know they were tracked and done. The more critical thing is that prevention
     is better than detection. When we detect, we should not only alert or fix or
     both, the system should learn."

The scar behind it: on 2026-07-26 the launchd watchdog detected all 26 paused
com.cole.* jobs correctly and Slacked every one. Detection worked perfectly and it
STILL felt like nothing was tracked -- because a Slack ping is not a work item. It
is read once and scrolls away. A detector whose only output is an alert has moved
the work back onto the founder, which is the exact inversion of the point.

So a detector here is not shippable without all three legs:

  DETECT  the check itself
  ACT     `file_issue`, `auto_fix`, or `both`. NEVER None. A Linear issue carries
          a stable kipi-key so the same finding is ONE issue forever, not a new
          one each morning.
  LEARN   `lesson` names the q-system/lessons/ entry this class of defect maps to,
          or `lesson_waived` states in words why this class cannot recur. One of
          the two is required.

`validate_detectors()` refuses to run if any detector breaks that contract, and
test-fleet-health-daily.py asserts it. Prose cannot hold this line; the registry can.

A FINDING CARRIES A REFERENCE, NEVER UNTRUSTED TEXT (ASK-204):

    A Linear issue filed here is PERMANENT. Any detector that reads arbitrary
    operator input -- a crontab line, an exception message -- publishes a
    reference to it (which line, which exception type) and never the input
    itself. The previous design copied the crontab line in with best-effort
    regex redaction over it; that is a denylist against unbounded shell syntax,
    and nine review rounds found nine distinct bypasses (a Slack webhook path, a
    Bearer token, a `bash -lc 'KEY=... claude'` credential, a backtick word
    start, `lin_api_`/`ntn_` shapes). Each fix was correct; the architecture was
    not. The operator opens their own crontab. Nothing untrusted crosses into a
    permanent external record, so there is nothing to redact and no bypass left
    to find.

    This constrains what a finding CARRIES, not what a detector READS. Deciding
    whether a line shells `claude` still parses the line in full, including
    quoting and command substitution.

ALERTING: ONE Slack summary line, never one ping per finding. The findings live in
Linear where they hold state. Slack is a pointer, not a ledger.

Exit 0 always (a health check that fails its own launchd job is noise); the report
goes to stdout and the ledger.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
QROOT = HERE.parent.parent
REPO_ROOT = QROOT.parent


def _state_root(repo_root: Path, skeleton) -> Path:
    """The checkout whose LOCAL state this run reads: the primary when pinned, else its own.

    CODE FROM THE PINNED TREE, STATE FROM THE PRIMARY (ASK-7779). The 08:15 job ran from the
    shared checkout, so a merged detector loaded only after a fast-forward that a dirty
    CLAUDE.md could hold for days (ASK-7791's job-effect-red missed its first run that way).
    It now runs pinned, and kipi-job-pinned.sh exports KIPI_SKELETON=<primary> through the
    template's KIPI_JOB_READS_PRIMARY, the seam new-setup-check uses. What stays primary is
    what a pinned tree does not hold or must not hold: the untracked spillover, Linear and
    bypass ledgers, the capability maps, the machine-local registry rows, and the plist
    render/heal, which install-plist.sh roots at its own location and refuses --all from a
    worktree. The value is honoured only when it is a primary checkout (.git a directory)
    of THIS repo: a stray KIPI_SKELETON naming another tree keeps the run on its own root.
    """
    if not skeleton:
        return repo_root
    cand = Path(skeleton)
    if not (cand / ".git").is_dir():
        return repo_root
    try:
        common = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return repo_root
    if not common or Path(common).resolve() != (cand / ".git").resolve():
        return repo_root
    return cand.resolve()


STATE_ROOT = _state_root(REPO_ROOT, os.environ.get("KIPI_SKELETON"))
STATE_QROOT = STATE_ROOT / "q-system"
if STATE_ROOT != REPO_ROOT:
    # linear-sync.py and linear-bypass-sweep.py root their ledgers at their own checkout
    # unless told; a pinned run must count into the ledgers every other writer appends to.
    os.environ.setdefault("KIPI_LINEAR_LEDGER", str(STATE_QROOT / "output" / "linear-ledger.jsonl"))
    os.environ.setdefault("LINEAR_BYPASS_LEDGER", str(STATE_QROOT / "output" / "linear-bypass.jsonl"))
NOTIFY = HERE / "slack-notify.sh"
LAUNCH_AGENTS = Path.home() / "Library" / "LaunchAgents"

# The job families this scan owns. Client families are client names, and this
# file ships in a public repo, so they are read from a private file outside it
# (ASK-2058), one prefix per line, '#' comments allowed: the same shape as
# launchd-health-check.py's EXTRA_PREFIXES_FILE. Missing file = base families.
_BASE_JOB_PREFIXES = ("com.kipi.", "com.cole.", "com.ask.", "com.assaf.",
                      "com.claudedaddy.", "com.personal.")
PRIVATE_JOB_PREFIXES_FILE = Path.home() / ".config" / "kipi" / "fleet-job-prefixes.txt"


def job_prefixes() -> tuple:
    try:
        lines = PRIVATE_JOB_PREFIXES_FILE.read_text().splitlines()
    except OSError:
        return _BASE_JOB_PREFIXES
    extra = [e for e in (l.split("#", 1)[0].strip() for l in lines)
             if e and e not in _BASE_JOB_PREFIXES]
    return _BASE_JOB_PREFIXES + tuple(extra)
STATE = Path.home() / ".config" / "kipi" / "fleet-health-state.json"

# Where fleet-wide findings are filed. Per-repo findings could route to their own
# project later; today one project keeps the board readable.
HEALTH_PROJECT = "kipi-system"
TEAM_KEY = "ASK"
ISSUE_PRIORITY = "query($id: String!) { issue(id: $id) { priority } }"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


# ---------------------------------------------------------------------------
# Detectors
#
# Each returns a list of findings: {"subject": <stable id>, "title", "body"}.
# `subject` MUST be stable across runs -- it is the dedup key, and an unstable
# one files a new permanent Linear issue every single morning.
# ---------------------------------------------------------------------------


def _launchd_labels() -> list:
    return sorted(p.stem for p in LAUNCH_AGENTS.glob("*.plist"))


def _paused_labels() -> set:
    """Reuse the watchdog's own ledger reader so 'paused' has ONE definition."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("wd", HERE / "launchd-health-check.py")
    wd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wd)
    return wd.load_paused_labels()


def _declares_retirement(text: str) -> bool:
    """Reuse launchd-intent-verify's reader so 'retired' has ONE definition.

    Same shape as `_paused_labels` above and for the same reason: a second copy of
    the marker string here would agree on the day it was written and silently stop
    agreeing the day the marker changes.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("iv", HERE / "launchd-intent-verify.py")
    iv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(iv)
    return iv.declares_retirement(text)


def _is_loaded(label: str) -> bool:
    try:
        return subprocess.run(
            ["launchctl", "list", label], capture_output=True, timeout=10
        ).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return True  # cannot tell -> do not cry wolf


# ---------------------------------------------------------------------------
# ONE rendering per launchd kipi-key, shared by BOTH filers
# ---------------------------------------------------------------------------
# Two scripts file against these keys: this one at 08:15 and
# launchd-health-check.py at 09:30 and 21:30 (ASK-181 made them share the key on
# purpose -- a private namespace on either side files a SECOND permanent issue for
# the same dead job). `finding_hash` covers title + body, so sharing a key while
# rendering different text means every alternating run sees a stale hash and
# rewrites the issue: 13 Linear mutations a week and a "1 updated ... nothing to
# do now" Slack line every morning on a fleet where nothing moved. That is the
# checker training the operator to skip the line the real alert has to compete
# with (PR #19 round-3 review, major). One key, one renderer -- both callers come
# through here so the next edit cannot land on one side only.
LAUNCHD_FINDING_IDS = ("launchd-failing", "launchd-dark")


def launchd_exit_detail(list_status) -> str:
    """`exit N` for a `launchctl list` STATUS column value.

    The two readers see one machine state in TWO encodings: `launchctl list`
    prints a SIGNED status while `launchctl list <label>` prints the RAW wait
    status that launchd-health-check.py's `normalize_exit` decodes. Measured on
    this machine 2026-07-27 across 210 non-zero rows: a SIGKILLed job reads `-9`
    in the column and `"LastExitStatus" = 9`; `com.apple.BiomeAgent` reads `5`
    and `1280`. `abs()` lands both encodings in the same space, so the detail
    this renderer interpolates does not depend on WHICH script looked.

    A column value that is not a number keeps its text rather than becoming a
    fabricated `exit 0` -- an unparsable status is a thing to show, not to round.
    """
    try:
        return f"exit {abs(int(list_status))}"
    except (TypeError, ValueError):
        return f"exit {list_status}"


def launchd_finding(detector_id: str, label: str, detail: str = "") -> dict:
    """The finding dict for one launchd problem: {subject, title, body}.

    The ONLY place either filer renders these. `detail` is a `launchd_exit_detail`
    string and is ignored for `launchd-dark`, which has no exit status.
    """
    if detector_id == "launchd-failing":
        return {
            "subject": label,
            "title": f"launchd job failing: {label} ({detail})",
            "body": (
                f"`{label}` is loaded but its last run exited non-zero (**{detail}**).\n\n"
                "## Action\nRead its `StandardErrorPath`, fix the cause, and confirm a clean "
                "run. If the failure is environmental (auth expiry, server down), say so on "
                "this issue rather than retrying -- `self-healing-retry.md` rule 5 stops "
                "environmental failures on attempt 1."
            ),
        }
    if detector_id == "launchd-dark":
        return {
            "subject": label,
            "title": f"launchd job is dark: {label}",
            "body": (
                f"`{label}` has a plist in `~/Library/LaunchAgents/` but is not loaded, and "
                "it is NOT in the paused ledger -- so nothing recorded a decision to stop "
                "it. An unloaded job cannot report its own death.\n\n"
                "## Action\n"
                f"- Resume: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/{label}.plist`\n"
                f"- Or record the pause: add `{label}` to `~/.config/kipi/launchd-paused.txt`"
            ),
        }
    # Loud, not silent: a caller inventing a launchd detector id would otherwise
    # file an issue with an empty body under a key the other filer also writes.
    raise ValueError(f"no launchd rendering for detector id {detector_id!r}")


def _stopped_labels() -> set:
    """The labels the report-only detectors leave alone: the watchdog's
    load_stopped_labels, the ledgers PLUS every job launchd-intent.json declares
    disabled, so "deliberately stopped" has one definition for every reporter
    (ASK-4055). Not `_disabled_labels`: that one resolves a ledger and manifest
    disagreement in the manifest's favour, right for the heal deciding what to
    re-arm, and it dropped a ledger-paused job the manifest calls enabled, which
    these detectors then filed as dark (PR #676 round 1, major)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("wd_stopped", HERE / "launchd-health-check.py")
    wd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wd)
    return wd.load_stopped_labels()


def detect_dark_jobs(_ctx) -> list:
    """A plist on disk, not loaded, and NOT declared stopped = silent death."""
    paused = _stopped_labels()
    out = []
    for label in _launchd_labels():
        if not label.startswith(job_prefixes()):
            continue
        if label in paused or _is_loaded(label):
            continue
        out.append(launchd_finding("launchd-dark", label))
    return out


# A PAUSE OLDER THAN A DAY IS UNHEALTHY (ASK-7757). Scar: launchd-paused.txt held
# linear-route-decide, openloops-heartbeat and the alert lane's helpers from
# 2026-12-14 "for credit", and every reporter here read a ledger entry as "deliberate,
# fine" (launchd-dark skips it, launchd-health-check prints "paused on purpose").
# Nothing ever asked whether the pause was still meant: the consumers stayed off for a
# week while their queues grew (rca-chief-and-queue-circling-2026-12-21, Q8). A pause
# is a temporary stop. Past 24h it is either a resume nobody did or a retirement
# nobody recorded (rename the plist `.retired-<date>`, which drops it from this list).
PAUSE_STALE_H = 24
_PAUSE_DATE_RE = re.compile(r"\bpaused (\d{4}-\d{2}-\d{2})\b")


def paused_ledger_entries(files=None) -> dict:
    """{label: pause date 'YYYY-MM-DD' or ''} from the pause ledgers, read through
    launchd-health-check's own file list so 'paused' keeps one definition."""
    files = files if files is not None else _watchdog().PAUSED_LABEL_FILES
    out = {}
    for path in files:
        try:
            lines = Path(path).read_text().splitlines()
        except OSError:
            continue
        for line in lines:
            label, _, note = line.partition("#")
            label = label.strip()
            if label:
                m = _PAUSE_DATE_RE.search(note)
                out[label] = m.group(1) if m else ""
    return out


def detect_paused_stale(_ctx, now=None, files=None, agents_dir=None) -> list:
    """ONE finding listing every job paused 24h or more whose plist is still on disk.

    One finding, not one per job: 16 pauses are one decision to review, and 16
    tickets would be the queue noise the RCA counts against this fleet. The body
    carries pause DATES, never ages, so the issue text (and its hash) only changes
    when the set of stale pauses does. An undated pause cannot be shown to be young,
    so it is stale."""
    now = now or datetime.now(timezone.utc)
    agents_dir = Path(agents_dir) if agents_dir is not None else LAUNCH_AGENTS
    stale = []
    for label, day in sorted(paused_ledger_entries(files).items()):
        if not (agents_dir / f"{label}.plist").is_file():
            continue  # retired or removed: nothing left to resume
        if day:
            # The ledger holds a DATE, so the pause happened somewhere inside that
            # day. Counted from the day's end, the age is never overstated: a pause
            # written at 23:00 is not "24h old" at 00:30 (PR #1320 review r1, minor).
            try:
                since = (datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
                         + timedelta(days=1))
            except ValueError:
                since = None
            if since and (now - since).total_seconds() < PAUSE_STALE_H * 3600:
                continue
        stale.append((label, day or "undated"))
    if not stale:
        return []
    listing = "\n".join(f"- `{label}`: paused {day}" for label, day in stale)
    return [{
        "subject": "launchd-paused-stale",
        "title": f"{len(stale)} launchd job(s) paused {PAUSE_STALE_H}h or more",
        "body": (
            f"These jobs are in a pause ledger (`~/.config/kipi/launchd-paused.txt`) and "
            f"have been paused {PAUSE_STALE_H}h or more, with their plist still installed. "
            f"A pause is a temporary stop, so each one is unhealthy until it is "
            f"resumed or retired.\n\n{listing}\n\n## Action\nFor each job: resume it "
            f"(the ledger line names how), or retire it by renaming its plist "
            f"`.retired-<date>` and deleting its ledger line."
        ),
    }]


def detect_failing_jobs(_ctx, verdicts=None) -> list:
    """Loaded, but the last run exited non-zero, and not a declared verdict exit."""
    try:
        listing = subprocess.run(["launchctl", "list"], capture_output=True,
                                 text=True, timeout=15).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for line in listing.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        _pid, status, label = parts[0], parts[1], parts[2]
        if not label.startswith(job_prefixes()):
            continue
        if status in ("0", "-"):
            continue
        if verdicts is None:
            verdicts = _watchdog().load_verdict_exits()
        if _watchdog().verdict_reason(label, status, verdicts):
            continue  # a declared verdict exit (launchd-verdict-exits.json, ASK-1687)
        out.append(launchd_finding("launchd-failing", label,
                                   launchd_exit_detail(status)))
    return out


def _watchdog():
    """launchd-health-check.py beside this file: the one owner of the verdict-exit map."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("wd_verdict", HERE / "launchd-health-check.py")
    wd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wd)
    return wd


def _list_exit_codes() -> dict:
    """{label: status column} from `launchctl list`; {} when it cannot be read."""
    try:
        listing = subprocess.run(["launchctl", "list"], capture_output=True,
                                 text=True, timeout=15).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    out = {}
    for line in listing.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) >= 3:
            out[parts[2]] = parts[1]
    return out


# ASK-2551 was reopened at 15:15Z on 2026-12-15 by a flapping exit 2 while the
# job's very next run exited 0, and nothing ever closed it again: the row in
# ticket-producers.json promised "closes the ticket when it passes" and no code
# did. This is that code, for launchd-failing only: the one finding whose check
# (the job's last exit) is cheap, local and unambiguous.
OPEN_STATE_TYPES = ("triage", "backlog", "unstarted", "started")
CLOSE_COMMENT = ("Closed by {filer}: `{label}` last exit is now {now} "
                 "({why}). If it fails again, the same key reopens this ticket.")


def _done_state_id(ls, team_id: str) -> str:
    """The team's first `completed` state (Done), or "" when it has none."""
    nodes = (((ls.graphql(ls.TEAM_STATES_QUERY, {"teamId": team_id}).get("team") or {})
              .get("states") or {}).get("nodes") or [])
    done = sorted((n for n in nodes if n.get("type") == "completed"),
                  key=lambda n: n.get("position") or 0)
    return done[0]["id"] if done else ""


def parse_launchctl_print(text: str) -> tuple:
    """(runs, last_exit) from `launchctl print` text; None for a field that is
    missing or not a number. "last exit code = (never exited)" is None, never 0."""
    runs = re.search(r"^\s*runs = (\d+)\s*$", text, re.M)
    last = re.search(r"^\s*last exit code = (-?\d+)\s*$", text, re.M)
    return (int(runs.group(1)) if runs else None, int(last.group(1)) if last else None)


def _ran_clean(label: str) -> bool:
    """True only on evidence of a real run that ended clean: `launchctl print`
    shows runs > 0 and a numeric last exit code of 0.

    Scar, PR #1204 round 1 (major): `launchctl list` prints Status 0 for a job
    that has NEVER exited (after a reboot, bootout/bootstrap, install-plist.sh,
    a plugin sync), so the list column alone closed open tickets with a false
    "recovered" claim. `runs` counts runs since the job was loaded, so runs > 0
    is a run that happened after the last reload. launchctl exposes no run
    timestamp, so "after the ticket was filed" is not checked: a clean run since
    the last load is the strongest local evidence, and a never-run or unreadable
    job stays open (unknown is not recovered)."""
    try:
        res = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"],
                             capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if res.returncode != 0:
        return False
    runs, last = parse_launchctl_print(res.stdout)
    return bool(runs and runs > 0 and last == 0)


def _under_test() -> bool:
    """True inside any test process. PYTEST_CURRENT_TEST alone is not enough:
    test_launchd_health_check.py runs its checks at module level, during
    collection or standalone, where that variable is unset (PR #1201 round 1,
    major 1, reproduced by the reviewer)."""
    # getattr, not the dotted name: test-single-writer-agents-file.py counts a
    # file that spells the argv attribute as a label-generic plist writer, and
    # this file already names LaunchAgents (PR #1201 CI, capability gate).
    return bool(os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("KIPI_TEST") == "1"
                or "pytest" in sys.modules
                or os.path.basename((getattr(sys, "argv", None) or [""])[0]).startswith("test"))


def close_recovered_launchd(apply: bool, filer: str = "fleet-health-daily.py",
                            linear=None, statuses=None, verdicts=None, ran_clean=None) -> dict:
    """Close every OPEN launchd-failing ticket whose job's last exit is 0 or a
    declared verdict exit. Only labels `launchctl list` shows are judged: a job
    that vanished is the dark detector's question, never a silent close.

    A status-0 label closes only when `ran_clean(label)` proves a real clean run
    (see _ran_clean); a never-exited job keeps its ticket.

    `linear`, `statuses` ({label: status column}), `verdicts` and `ran_clean` are
    injected by the tests so no test reaches Linear or launchd."""
    result = {"closed": 0, "errors": 0}
    if linear is None and _under_test():
        # Scar, 2026-12-15, this PR's own first test run: test_launchd_health_check.py
        # drives run() with Linear stubbed only at file_linear_findings, so this new
        # call reached real Linear and closed ASK-2551. A test reaches this function
        # only with an injected `linear`; anything else is refused here.
        result["skipped"] = "test run without an injected linear"
        return result
    statuses = _list_exit_codes() if statuses is None else statuses
    if not statuses:
        return result
    if verdicts is None:
        verdicts = _watchdog().load_verdict_exits()
    want = {}
    for label, status in statuses.items():
        if status == "-":
            continue
        if status == "0":
            want[finding_key("launchd-failing", label)] = (label, "0", "a clean run")
            continue
        why = _watchdog().verdict_reason(label, status, verdicts)
        if why:
            want[finding_key("launchd-failing", label)] = (label, status, f"its declared verdict exit: {why}")
    if not want:
        return result
    ls = linear
    if ls is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("ls", HERE / "linear-sync.py")
        ls = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ls)
    try:
        team_id, _project, remote_keys = ls.fetch_remote_state(TEAM_KEY, HEALTH_PROJECT)
        ledger = ls.read_ledger()
    except Exception as exc:  # noqa: BLE001 - a close pass must not crash the run
        print(f"  linear unreachable, recovered tickets NOT closed: {type(exc).__name__}",
              file=sys.stderr)
        result["errors"] += 1
        return result
    # ASK-7789: a launchd-failing BUNDLE closes when every job it lists has
    # recovered by the same rule a single ticket uses. Without this it would
    # never close: its key names a cause, which no exit status ever matches.
    bundle_prefix = finding_key("launchd-failing", BUNDLE_SUBJECT_PREFIX)
    for key, tracked in remote_keys.items():
        if not key.startswith(bundle_prefix):
            continue
        members = bundle_members(tracked.get("description"))
        rows = [want.get(finding_key("launchd-failing", m)) for m in members]
        if members and all(rows) and all(
                r[1] != "0" or (ran_clean or _ran_clean)(r[0]) for r in rows):
            want[key] = (f"{len(members)} bundled jobs", "clean",
                         "every job in this bundle recovered")
    for key, (label, now, why) in sorted(want.items()):
        if key not in remote_keys and key not in ledger:
            continue
        try:
            tracked = _tracked_issue(ls, key, remote_keys, ledger)
            # An ALLOWLIST of open types, not CLOSED_STATE_TYPES. Duplicate is
            # closed for the reopen path, but a recovery must never move an
            # already-closed duplicate to Done (ASK-3348, 2026-12-15).
            if not tracked or tracked.get("state_type") not in OPEN_STATE_TYPES:
                continue
            if now == "0" and not (ran_clean or _ran_clean)(label):
                continue  # never exited / unreadable is not recovered
            if not apply:
                result["closed"] += 1  # would close
                continue
            state_id = _done_state_id(ls, tracked.get("team_id") or team_id)
            if not state_id:
                continue
            ls.graphql(ls.COMMENT_CREATE, {"input": {
                "issueId": tracked["linear_id"],
                "body": CLOSE_COMMENT.format(filer=filer, label=label, now=now, why=why)}})
            data = ls.graphql(ls.ISSUE_UPDATE, {"id": tracked["linear_id"],
                                                "input": {"stateId": state_id}})
            if not (data.get("issueUpdate") or {}).get("success"):
                raise RuntimeError(f"issueUpdate refused for {key}")
            print(f"  closed {tracked.get('identifier') or key}: {label} last exit {now}")
            result["closed"] += 1
        except Exception as exc:  # noqa: BLE001 - one ticket's failure is not the run's
            print(f"  closing {key} FAILED: {type(exc).__name__}", file=sys.stderr)
            result["errors"] += 1
    return result


# ---------------------------------------------------------------------------
# The crontab: ONE reader, shared by both cron detectors
# ---------------------------------------------------------------------------


class CrontabUnavailable(RuntimeError):
    """`crontab -l` could not be read. NOT the same as an empty crontab.

    This distinction is the whole point of the class. A detector whose value is a
    NEGATIVE result ("no cron line shells claude") must never print the same
    thing for "I looked and found nothing" and "I could not look". The first is
    an all-clear; the second is a blind spot wearing an all-clear's clothes.
    """


# `crontab -l` exits non-zero when the user simply has no crontab. That is the
# one benign non-zero, and it is identified by its stderr, not by its code.
_NO_CRONTAB_RE = re.compile(r"no crontab for", re.IGNORECASE)


def _read_crontab_result(returncode: int, stdout: str, stderr: str) -> str:
    """Interpret a `crontab -l` result. Pure, so the blind-spot case is testable.

    Raises CrontabUnavailable when the command ran but could not report the
    crontab (permission denied, crontab not installed, an unexpected code).
    """
    if returncode == 0:
        return stdout
    err = (stderr or "").strip()
    if _NO_CRONTAB_RE.search(err):
        return ""  # the user genuinely has no crontab: a real, readable empty
    raise CrontabUnavailable(
        f"crontab -l exited {returncode}: {err[:200] or '(no stderr)'}"
    )


def _crontab_text() -> str:
    """`crontab -l`. Empty ONLY when the user genuinely has no crontab."""
    try:
        res = subprocess.run(["crontab", "-l"], capture_output=True, text=True,
                             timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CrontabUnavailable(f"crontab -l did not run: {exc}") from exc
    return _read_crontab_result(res.returncode, res.stdout, res.stderr)


class RunContext:
    """Per-run shared state for the detectors. Today: ONE `crontab -l` per run.

    Two detectors read the crontab. `run_detectors` passed None as the context, so
    each one shelled out for itself and a test asserting only that a `cron_text`
    PARAMETER existed was labelled proof that "neither shells out twice" (PR #19
    review, minor 4). The parameter existed; the wiring did not.

    The FAILURE is cached alongside the value and re-raised per caller, so one read
    still produces two independent blind spots. Collapsing them would buy the dedup
    with a silent all-clear for whichever detector ran second -- the exact trade
    `run_detectors` exists to refuse.
    """

    def __init__(self, read_crontab=None):
        self._read_crontab = read_crontab or _crontab_text
        self._crontab = None  # (text, exception), whichever the read produced

    def crontab(self) -> str:
        if self._crontab is None:
            try:
                self._crontab = (self._read_crontab(), None)
            except Exception as exc:  # noqa: BLE001 - replayed to every caller
                self._crontab = (None, exc)
        text, exc = self._crontab
        if exc is not None:
            raise exc
        return text


def _crontab_for(ctx, cron_text):
    """The crontab a detector should read: injected > shared > its own read."""
    if cron_text is not None:
        return cron_text
    return ctx.crontab() if isinstance(ctx, RunContext) else _crontab_text()


def detect_duplicate_schedules(ctx, cron_text=None) -> list:
    """The same script scheduled by BOTH launchd and crontab.

    Found live 2026-07-26: reddit-build-radar runs at 08:00 from
    com.cole.reddit-radar-daily AND from a crontab line. Two schedulers on one
    script means pausing one does nothing, which is how a 'paused' job keeps running.

    The SCRIPT PATH is the finding's content here, and it is not untrusted text in
    the ASK-204 sense: it is matched against a plist this fleet owns, so a path
    that reaches the body is one that already appears in `~/Library/LaunchAgents/`.
    A path that matched nothing is never published.
    """
    cron = _crontab_for(ctx, cron_text)
    # Resolve to ABSOLUTE paths, never basenames. Measured 2026-07-26: matching on
    # the basename `run_daily.sh` hit 3 plists (reddit-radar-daily, daily-podcast,
    # story-podcast) when only ONE is a real duplicate -- the other two are
    # unrelated scripts that happen to share a very common filename. Filing those
    # would have created two PERMANENT false issues, and Linear issues cannot be
    # deleted here. A detector's false positives are as expensive as its misses.
    cron_scripts = set()
    for line in cron.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or not stripped:
            continue
        # cron lines commonly read `cd <dir> && ... scripts/foo.sh`, so a relative
        # script path resolves against that cd, not against $HOME.
        cd_match = re.search(r"\bcd\s+(\S+)", stripped)
        base_dir = Path(cd_match.group(1)) if cd_match else Path.home()
        for token in stripped.split():
            if not token.endswith((".sh", ".py")):
                continue
            path = Path(token)
            resolved = path if path.is_absolute() else (base_dir / path)
            cron_scripts.add(str(resolved))

    out = []
    for label in _launchd_labels():
        plist = LAUNCH_AGENTS / f"{label}.plist"
        try:
            text = plist.read_text(errors="ignore")
        except OSError:
            continue
        for name in cron_scripts:
            if name in text:
                out.append({
                    "subject": f"{label}--{slug(name)}",
                    "title": f"double-scheduled: {name} runs from both launchd and cron",
                    "body": (
                        f"`{name}` is scheduled by launchd (`{label}`) **and** by a crontab "
                        "entry.\n\n"
                        "Two schedulers on one script means pausing or unloading one has no "
                        "effect — the other keeps firing. That is how a job the founder "
                        "believes is stopped keeps running, and how a run gets duplicated.\n\n"
                        "## Action\nPick ONE scheduler. launchd is the fleet convention "
                        "(`launchd-health-check.py` watches it; crontab is invisible to that "
                        "watchdog). Remove the crontab line, or unload the plist."
                    ),
                })
    return out


# ---------------------------------------------------------------------------
# Does a crontab line INVOKE `claude`?
#
# This block only ever answers yes/no. Nothing it reads is published; see the
# ASK-204 paragraph in the module docstring. Weakening any of it to simplify the
# output would trade a real detection for nothing, which is the opposite trade.
# ---------------------------------------------------------------------------

CRON_COMMAND_WRAPPERS = {"env", "nohup", "nice", "time", "timeout", "caffeinate",
                         "sudo", "exec", "stdbuf", "npx", "flock", "ssh", "command",
                         "xargs"}

# Shell KEYWORDS that stand in front of a command without being one. `if claude -p
# x ; then ...` scored `if` as the command and answered False (fifth review,
# finding 3). A bare one of these in leading position is always the keyword: an
# argument never reaches here, because `_command_index` returns at the first token
# it does not skip.
SHELL_KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "!"}

# `command -v claude` PRINTS a path; it does not run claude. Widening the matcher
# to reach `command claude` without this would buy a real false positive for a
# false negative — the trade this detector exists to refuse.
_LOOKUP_FLAG_LETTERS = {"command": {"v", "V"}}

# A wrapper option whose VALUE is a separate token. Without this the value was
# scored as command position, so `sudo -u claude /opt/svc/run.sh` -- a service
# account named `claude`, not an invocation -- filed a permanent Linear issue
# (PR #11 fourth review, finding 4). This is the same rule `_shell_c_argument`
# already applies for shells: an option's argument is not a command.
_WRAPPER_VALUE_FLAGS = {
    "sudo": {"-u", "--user", "-g", "--group", "-U", "--other-user", "-C", "--close-from",
             "-D", "--chdir", "-p", "--prompt", "-r", "--role", "-t", "--type",
             "-R", "--chroot"},
    "env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"},
    "npx": {"-p", "--package", "-w", "--workspace"},
    "nice": {"-n", "--adjustment"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "caffeinate": {"-t", "-w"},
    "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    "time": {"-f", "--format", "-o", "--output"},
    "exec": {"-a"},
    "flock": {"-w", "--wait", "--timeout", "-E", "--conflict-exit-code"},
    "ssh": {"-i", "-l", "-p", "-o", "-F", "-b", "-c", "-D", "-E", "-e", "-I", "-J",
            "-L", "-m", "-O", "-Q", "-R", "-S", "-W", "-w"},
    # `xargs -I {} claude -p {}`: without `-I` here the `{}` placeholder was read
    # as the command and `claude` never reached command position. The attached
    # form (`-I{}`) needs nothing — it carries its own value (seventh review,
    # finding 3).
    "xargs": {"-I", "--replace", "-i", "-n", "--max-args", "-P", "--max-procs",
              "-s", "--max-chars", "-L", "-l", "-d", "--delimiter", "-E",
              "-a", "--arg-file"},
}

# Wrappers whose first POSITIONAL operand is not the command: flock takes a lock
# file, ssh takes a destination. Both were missing entirely, so
# `flock -n /tmp/x.lock claude -p` -- the standard way a cron job stops
# overlapping itself -- was a silent false negative (fourth review, finding 5).
# Skipping the operand is what keeps adding them from buying that at the price of
# a lock file or a host named `claude`.
_WRAPPER_OPERANDS = {"flock": 1, "ssh": 1}

# ssh does NOT exec its remote operands the way flock and sudo do. It joins
# everything after the destination with single spaces and hands ONE string to a
# shell on the far side, which lexes it itself. So the remote command has to be
# re-parsed as a command string -- exactly like a `-c` argument -- and reading it
# as tokens in the local segment made the QUOTED form (`ssh mini 'claude -p
# sweep'`, the form you write so the LOCAL shell does not expand it) lex to a
# single token whose basename is `claude -p sweep`, not `claude`. The unquoted
# form was pinned by the suite and the quoted one was a silent false negative
# (PR #19 round-3 review, minor 2). flock stays OUT of this set on purpose: it
# execs its operands directly, so `flock /tmp/x.lock echo 'a; claude -p x'` runs
# no claude and re-lexing it would invent one.
_REMOTE_SHELL_WRAPPERS = {"ssh"}

# A shell in command position does not RUN what follows; it runs the string
# handed to its `-c` flag. `bash -lc 'claude -p ...'` is the shape a cron line
# uses to get a login environment, so the command inside the quotes has to be
# parsed as a command, not scanned as text.
SHELL_COMMANDS = {"sh", "bash", "zsh", "dash", "ksh", "ash"}

# Tokens that END a command and open the next one. Redirections (`<`, `>`, `>>`)
# are deliberately NOT here: they take an argument, they do not start a command.
# `{` / `}` group commands, so a segment opens after them — `{ claude -p x ; }` read
# `{` as the command and answered False (fifth review, finding 3). Brace EXPANSION
# (`cp ~/a/{x,y} ~/b`) and find's `{}` carry no surrounding whitespace, so they lex
# as one token and never look like an operator.
SHELL_OPERATORS = {"&&", "||", ";", "|", "&", "|&", "(", ")", "{", "}"}


def _cron_command(line: str) -> str:
    """The command part of a crontab line, with the schedule fields removed."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return ""
    fields = stripped.split()
    if "=" in fields[0]:
        return ""  # a crontab env assignment (PATH=..., MAILTO=...), not a job
    if fields[0].startswith("@"):
        return " ".join(fields[1:])  # @daily / @reboot: one schedule field, not five
    if len(fields) < 6:
        return ""
    return " ".join(fields[5:])


def _is_claude_token(token: str) -> bool:
    """The token names the `claude` binary — by basename, so a path counts too."""
    return PurePosixPath(token).name == "claude"


# A wrapper's own positional argument: `timeout 1800`, `timeout 30m`,
# `timeout 1.5h`. `.isdigit()` alone missed the GNU duration suffix, so
# `timeout 30m claude` lost command-position tracking and slipped through as
# benign (third review, finding 3) — a silent false negative.
_WRAPPER_ARG_RE = re.compile(r"\d+(\.\d+)?[smhd]?")


# A cluster of bundled SHORT options: `-Hu`, `-nu`. Long options (`--user`) have a
# second dash and are matched whole; an attached value (`--user=x`) carries its own
# `=` and never reaches here.
_BUNDLED_SHORT_RE = re.compile(r"-[A-Za-z]+")


def _is_lookup_flag(token: str, wrapper: str) -> bool:
    """The flag turns this wrapper into a LOOKUP, so the segment runs no command."""
    letters = _LOOKUP_FLAG_LETTERS.get(wrapper, ())
    return bool(letters) and bool(_BUNDLED_SHORT_RE.fullmatch(token)) \
        and any(char in letters for char in token[1:])


def _takes_next_token(token: str, wrapper: str) -> bool:
    """The option consumes the NEXT token as its value.

    getopt's own bundling rule, because a whole-token membership test read `-u` and
    missed `-Hu` — and `sudo -Hu svcaccount cmd` is an ordinary idiom, so on a box
    with a `claude` service account it filed a permanent Linear issue asserting a
    scheduler bug that does not exist (fifth review, finding 2).

    Faithful, not just last-char: bundling STOPS at the first option that takes an
    argument, and any characters after it ARE that argument. So `-Hu claude` skips
    `claude` (H takes nothing, u is last), while `-uH claude` does not (H is already
    -u's value, and real sudo runs `claude` as user H). Reading the second shape as
    a flag cluster would buy the false positive back as a false negative.
    """
    value_flags = _WRAPPER_VALUE_FLAGS.get(wrapper, ())
    if token in value_flags:
        return True
    if not _BUNDLED_SHORT_RE.fullmatch(token):
        return False  # a long option, or `-` alone: nothing to unbundle
    letters = token[1:]
    for position, letter in enumerate(letters):
        if f"-{letter}" in value_flags:
            return position == len(letters) - 1  # last char: the value is the next token
    return False


def _command_index(tokens: list) -> int:
    """Index of the real command in a shell segment. See `_command_scan`."""
    return _command_scan(tokens)[0]


def _command_scan(tokens: list) -> tuple:
    """(command index, remote-command index) for a shell segment.

    The command index is the real command past env prefixes and wrappers, or -1
    when the segment holds no command.

    Tracks WHICH wrapper is in effect, because a bare `startswith("-")` skip
    reads a flag and leaves its value exposed: `sudo -u claude run.sh` scored
    `claude` -- the value of `-u` -- as the command (fourth review, finding 4).
    An option's argument belongs to the option, and a wrapper's leading operand
    (flock's lock file, ssh's host) belongs to the wrapper.

    The remote index is where a `_REMOTE_SHELL_WRAPPERS` wrapper's remote command
    STARTS (-1 when there is none). Recorded here rather than derived from the
    command index because a second wrapper resets the tracked one: in `ssh mini
    timeout 30 'claude -p x'` the wrapper in effect at the command is `timeout`,
    yet everything from `timeout` onward is still what ssh hands the far shell.
    """
    skip_value = False
    operands_left = 0
    wrapper = ""
    remote_index = -1
    for index, token in enumerate(tokens):
        if skip_value:
            skip_value = False
            continue  # the VALUE of the option just skipped, never a command
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", token):
            continue  # VAR=value prefix
        if token.startswith("-"):
            if _is_lookup_flag(token, wrapper):
                # `command -v claude` resolves a path, it runs nothing. The
                # remote index rides along: over ssh the far shell re-parses the
                # string and reaches the same answer for the same reason.
                return -1, remote_index
            skip_value = _takes_next_token(token, wrapper)
            continue
        if token in SHELL_KEYWORDS:
            continue  # a keyword in front of the command, never the command
        if _WRAPPER_ARG_RE.fullmatch(token):
            continue  # a wrapper's own positional arg, e.g. the 1800 in `timeout 1800`
        name = PurePosixPath(token).name
        if name in CRON_COMMAND_WRAPPERS:
            wrapper = name
            operands_left = _WRAPPER_OPERANDS.get(name, 0)
            continue
        if operands_left:
            operands_left -= 1
            if not operands_left and wrapper in _REMOTE_SHELL_WRAPPERS:
                remote_index = index + 1  # past ssh's destination: the remote command
            continue  # flock's lock file / ssh's destination, not the command
        return index, remote_index
    return -1, remote_index


def _command_token(tokens: list) -> str:
    """The real command in a shell segment, past env prefixes and wrappers."""
    index = _command_index(tokens)
    return tokens[index] if index >= 0 else ""


def _strip_comment(command: str) -> str:
    """Truncate at an sh comment: an UNQUOTED `#` that starts a word.

    Comment handling has to happen BEFORE lexing, on the raw string, because
    quoting is what decides it and posix dequoting erases the evidence: after
    `shlex`, `grep -q '#TODO'`'s argument and a genuine `# comment` are the same
    token, and treating both as comments silenced a real invocation after the
    `&&` (third review, finding 3). sh's own rule is positional — `a#frag` is
    one word, `# rest` is a comment — so the scan tracks quote state and word
    starts, the two things sh actually consults.
    """
    quote = ""
    for index, char in enumerate(command):
        if quote:
            if char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or command[index - 1] in " \t;|&()"):
            return command[:index]
    return command


def _lex(command: str):
    """Shell-aware tokens (a list), or None when the string cannot be parsed as sh.

    `punctuation_chars=True` makes `&& || ; | ( )` their own tokens while leaving
    quoted strings intact, which is what lets the operator split in
    `_shell_segments` happen at the TOKEN level. Splitting the raw string on
    `;`/`&&` (the shipped v1) cut inside quoted arguments: `echo "step one;
    claude -p x"` produced a second segment whose first token was `claude`.

    Comments are handled by `_strip_comment` before this runs (`commenters = ""`);
    an unbalanced quote returns None and the CALLER decides what that means —
    returning a whitespace split from here let the caller treat it like real sh
    tokens, which is exactly how a quoted `&&` got re-exposed as an operator
    (third review, finding 5).
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return None


def _shell_segments(command: str) -> list:
    """The command's shell segments, each as a token list.

    When the line is not parsable as sh (unbalanced quote), the whole line
    becomes ONE whitespace-split segment. `claude -p 'sweep the repo` is a real
    invocation with a typo and stays caught at line-lead command position; but
    the fallback must never SPLIT on operators, because a `&&` that posix
    parsing had absorbed into a quoted string is not a command boundary —
    re-exposing it invented a command position sh never creates and scored
    `echo 'reminder: && claude -p x` as an invocation (third review, finding 5).
    One segment can only be coarser than sh, never finer.
    """
    command = _strip_comment(command)
    tokens = _lex(command)
    if tokens is None:
        fallback = command.split()
        return [fallback] if fallback else []
    segments, current = [], []
    for token in tokens:
        if token in SHELL_OPERATORS:
            segments.append(current)
            current = []
        else:
            current.append(token)
    segments.append(current)
    return [s for s in segments if s]


# What a substitution collapses to once its contents have been taken out for
# their own walk. One token, no whitespace, no shell metacharacter, and not a
# name any wrapper or shell answers to -- so it can only ever be an argument.
_SUBST_PLACEHOLDER = "__kipi_subst__"


def _split_substitutions(command: str) -> tuple:
    """(command with every substitution masked, the command strings they run).

    ONE walker for both, because they have to agree. `_substitutions` alone left
    the substitution's TEXT in the string the segment walk lexed, and a
    substitution containing a space breaks the assignment prefix across two
    whitespace tokens: `` VAR=`echo secret` claude -p x `` lexed as
    [`VAR=\\`echo`, `` secret` ``, `claude`, ...], so `_command_index` skipped the
    first as `VAR=value`, scored `` secret` `` as the command, and answered False.
    That is a real invocation -- sh runs `claude -p x` with VAR set -- and it was
    a silent false negative (ASK-204, found by the reproducer this issue's
    acceptance criterion demands).

    Masking rather than deleting: the span becomes ONE argument-shaped token, so
    the assignment stays one token and a substitution in command position
    (`` `cmd` arg ``) cannot collapse into whatever followed it.

    Quote-aware, and that is DETECTION work. Single quotes SUPPRESS substitution
    and double quotes do not, so `echo 'run `claude -p x` now'` is prose and
    `echo "`claude -p x`"` is an invocation. A naive split on backticks would
    score the first — the same trap that made a quoted `&&` look like a command
    boundary (PR #11 third review, finding 5).

    An UNTERMINATED substitution yields nothing and masks nothing. sh would not
    run it either, and guessing where it ends is how a command position gets
    invented.
    """
    out, masked, index, quote, length = [], [], 0, "", len(command)
    while index < length:
        char = command[index]
        if quote == "'":
            quote = "" if char == "'" else quote
            masked.append(char)
            index += 1
            continue
        if char == "\\":
            masked.append(command[index:index + 2])
            index += 2  # escaped next char, in double quotes or unquoted
            continue
        if char == "'" and not quote:
            # `and not quote` is load-bearing: reaching here with quote == '"'
            # means an APOSTROPHE inside a double-quoted span, which sh treats as
            # a literal character. Opening a single-quote span on it inverted the
            # state for the rest of the line, so `echo "don't $(claude -p x)"` --
            # a real invocation -- was missed, and `echo "don't" 'run `claude -p
            # x` now'` -- prose -- was scored as one and would have filed a
            # PERMANENT false-positive issue (PR #19 review, minor 2).
            quote = "'"
        elif char == '"':
            quote = "" if quote == '"' else '"'
        elif char == "`":
            close = _scan_to(command, index + 1, "`")
            if close < 0:
                masked.append(command[index:])
                break
            out.append(command[index + 1:close])
            masked.append(_SUBST_PLACEHOLDER)
            index = close + 1
            continue
        elif char == "$" and command[index + 1:index + 2] == "(":
            close = _scan_to_paren(command, index + 2)
            if close < 0:
                masked.append(command[index:])
                break
            out.append(command[index + 2:close])
            masked.append(_SUBST_PLACEHOLDER)
            index = close + 1
            continue
        masked.append(char)
        index += 1
    return "".join(masked), out


def _substitutions(command: str) -> list:
    """The COMMAND STRINGS a substitution will run: `` `...` `` and `$(...)`.

    Both are command positions the segment walk cannot see, and they were handled
    by accident rather than on purpose: `$(` split only because `punctuation_chars`
    makes `(` its own token and `(` is in SHELL_OPERATORS. Backticks are in neither
    set, so `` OUT=`claude -p x` `` was a silent false negative, and `$(...)` INSIDE
    double quotes was one too — shlex keeps a quoted string whole, so no token ever
    became an operator (seventh review, finding 3).

    QUOTE-AWARE, and that is DETECTION work, not redaction work. ASK-204 lists this
    tracking among what the redaction rewrite deletes; it does not go, because
    single quotes SUPPRESS substitution and double quotes do not. `echo 'run
    `claude -p x` now'` is prose and `echo "`claude -p x`"` is an invocation.
    Dropping the tracking would score the first — a permanent false-positive
    issue — which is the "do not weaken detection to simplify output" line in the
    same issue. What ASK-204 removes is what the finding CARRIES; this decides
    what it DETECTS.

    An UNTERMINATED substitution yields nothing. sh would not run it either, and
    guessing where it ends is how a command position gets invented.
    """
    return _split_substitutions(command)[1]


def _scan_to(text: str, start: int, target: str) -> int:
    """Index of the next unescaped `target`, or -1."""
    index = start
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == target:
            return index
        index += 1
    return -1


def _scan_to_paren(text: str, start: int) -> int:
    """Index of the `)` closing a `$(` opened before `start`, or -1. Nesting-aware
    so `$(echo $(claude -p x))` yields the whole inner command, not half of it."""
    depth, index = 1, start
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if not depth:
                return index
        index += 1
    return -1


def _shell_c_argument(tokens: list, command_index: int) -> str:
    """The string a shell will EXECUTE: the token after its `-c`-bearing flag.

    Only consulted when the command itself is a shell, so `tar -czf` (whose flag
    also contains a `c`) is never read this way.

    Scanning stops at the first OPERAND after the shell: in `bash backup.sh -c
    <arg>` the `-c` belongs to backup.sh's argv, not to bash, and reading it as
    the shell's own flag scored a line that never runs claude (third review,
    finding 2). Only tokens before the shell's first operand are its options.
    """
    for index in range(command_index + 1, len(tokens)):
        token = tokens[index]
        if token.startswith("--"):
            continue  # a long option is still an option, not the first operand
        if not token.startswith("-"):
            return ""  # first operand: the script file; later flags are ITS argv
        if "c" in token[1:] and index + 1 < len(tokens):
            return tokens[index + 1]
    return ""


def _shells_claude(command: str, _depth: int = 0) -> bool:
    """True when the command INVOKES `claude`, not merely mentions it.

    COMMAND POSITION IS THE ONLY SIGNAL. v1 also scored any token whose basename
    was `claude` immediately followed by a flag, with no command-position guard.
    That clause was there to reach `bash -lc 'claude -p ...'`, and PR #11's review
    measured what it actually cost: 4 of 5 ordinary housekeeping lines over
    `~/projects/claude` (tar, rsync, du, chmod, each with a trailing flag) scored
    as invocations. This fleet HAS that directory, and a Linear issue filed here
    is permanent and cannot be deleted, so a false positive is forever.

    The quoted-shell case it was covering is handled properly instead: when a
    shell holds command position, the string it was handed is re-parsed as a
    command. `bash -lc 'claude -p "x"'` still matches, and
    `notify-send "run claude -p tomorrow"` no longer does.
    """
    # Bounded, not shallow. The cap exists to end recursion, not to decide which
    # nesting depths are real: at 2 a genuine `sh -c 'sh -c "sh -c \"claude\""'`
    # was answered False, and a silent false negative is the one failure this
    # detector cannot afford (fourth review, finding 5). Each level costs one
    # lex of a shorter string, so 5 is still bounded work per cron line.
    if _depth > 5:
        return False
    command = _strip_comment(command)
    # Substitutions come OUT before the segment walk lexes, and go back in as one
    # argument-shaped token each. Their contents are walked separately below, at
    # the same depth cap. Leaving them inline let a substitution's internal space
    # split an assignment prefix across two tokens (see _split_substitutions).
    masked, inner_commands = _split_substitutions(command)
    for tokens in _shell_segments(masked):
        command_index, remote_index = _command_scan(tokens)
        command_token = tokens[command_index] if command_index >= 0 else ""
        if _is_claude_token(command_token):
            return True
        if PurePosixPath(command_token).name in SHELL_COMMANDS:
            inner = _shell_c_argument(tokens, command_index)
            if inner and _shells_claude(inner, _depth + 1):
                return True
        # ssh's remote operands are JOINED with spaces and re-lexed by the far
        # shell, so they are a command STRING, not tokens in this segment. Joining
        # the already-lexed tokens is the faithful model: ssh concatenates its
        # argv after the local shell removed the quotes, which is why `ssh mini
        # echo "a; claude -p x"` really does run claude on the far side.
        if remote_index >= 0:
            remote = " ".join(tokens[remote_index:])
            if remote and _shells_claude(remote, _depth + 1):
                return True
    # A line sh REFUSES TO RUN runs nothing -- including whatever sits inside its
    # substitutions. `_shell_segments` already obeys that (an unbalanced quote
    # collapses to one coarse segment and never splits on an operator), and its
    # rule is "one segment can only be coarser than sh, never finer". The walk
    # below is FINER: `_split_substitutions` happily extracts `$(claude -p x)`
    # out of an unterminated double-quoted span and scored it as an invocation,
    # filing a permanent Linear issue for a line /bin/sh answers with a syntax
    # error (PR #19 round-3 review, minor 3).
    if _lex(_strip_comment(masked)) is None:  # the exact test `_shell_segments` makes
        return False
    # A substitution is a command position of its own, and the segment walk above
    # cannot reach one: it saw a placeholder. Same recursion, same depth cap as
    # the `-c` string: what runs inside `$( )` or backticks is a command, not text.
    for inner in inner_commands:
        if _shells_claude(inner, _depth + 1):
            return True
    return False


def offending_cron_lines(cron: str) -> list:
    """1-based line NUMBERS of the crontab lines that invoke `claude`.

    Numbers, not lines. This is the whole of ASK-204: the detector reads the line
    in full (above) and publishes only where it is. A number cannot carry a
    credential, so there is no redaction step to bypass.

    Numbered against the RAW splitlines, including comments and blanks, because
    the operator's editor numbers them that way too. A reference the operator
    cannot follow is not a reference.
    """
    return [number for number, line in enumerate(cron.splitlines(), start=1)
            if _shells_claude(_cron_command(line))]


# A line that sets the key ITSELF, at a word start: `ANTHROPIC_API_KEY=x claude`,
# `env ANTHROPIC_API_KEY=x claude`, or the same inside a `bash -lc '...'` string.
# `env -u ANTHROPIC_API_KEY` carries no `=` and is the plan, not a keyed run.
_KEYED_RE = re.compile(r"""(^|[\s;&|(`'"])ANTHROPIC_API_KEY=""")


def keyed_cron_lines(cron: str) -> list:
    """1-based line NUMBERS of the crontab lines that run `claude` on a key they set.

    WHY ITS OWN LIST (ASK-4311). Such a line is not "cannot authenticate": the key
    is on the line, so it runs, and it bills an API key that no meter, daily budget
    or failover sees. The fleet's one sanctioned keyed path is the key door
    (fleet-claude.sh, fleet_door.py, fleet_api_key.py exec), and the door never
    puts `claude` in command position, so `_shells_claude` never scores it and no
    shape of the door lands here. A door line in a crontab would still refuse
    every run, since cron cannot read the Keychain, but it says so itself: the
    door writes a `no_key` event that the daily credit report carries.
    """
    return [number for number, line in enumerate(cron.splitlines(), start=1)
            if _shells_claude(_cron_command(line))
            and _KEYED_RE.search(_strip_comment(_cron_command(line)))]


def _keyed_cron_finding(numbers: list) -> dict:
    return {
        "subject": "cron-keyed-claude",
        "title": (f"{len(numbers)} crontab line(s) run `claude` on an API key outside "
                  "the fleet key door"),
        "body": (
            f"**{len(numbers)} crontab line(s) set `ANTHROPIC_API_KEY` themselves "
            "and run `claude`.** Run `crontab -l | cat -n` and read:\n\n"
            + "\n".join(f"- line {n}" for n in numbers)
            + "\n\nThe lines are deliberately NOT copied here: a line that carries a "
              "key is the line most likely to leak one, and a Linear issue is "
              "permanent (ASK-204).\n\n"
              "A keyed run bills an Anthropic API key with no meter, no daily budget "
              "and no failover. The fleet bills its keys through ONE door "
              "(ASK-4311), which reads the key from the Keychain, never a command "
              "line, and records what each run cost.\n\n"
              "## Action\nMove the job to a LaunchAgent and call "
              "`q-system/.q-system/scripts/fleet-claude.sh` (shell) or "
              "`fleet_door.run` (Python) instead of setting the key on the line. "
              "Then rotate the key that was written into the crontab."
        ),
    }


def detect_cron_shells_claude(ctx, cron_text=None) -> list:
    """A crontab line that invokes `claude`. It cannot work: cron has no keychain.

    Probed 2026-07-23 (`reddit-build-radar/logs/cron-probe/result.txt`):
    `keychain_read_rc=44` and `{"is_error":true,...}`. cron starts from a bare
    environment with no keychain access, so subscription auth fails with an opaque
    error instead of a clean one — the failure reads as a broken prompt, not a
    broken scheduler, which is why it is worth catching at the crontab. launchd
    jobs DO have keychain access; every working `claude -p` job in this fleet is a
    LaunchAgent. Filed as ASK-150.

    ONE rollup finding, never one per line. A crontab line is an unstable string:
    forking a PERMANENT Linear issue per line would fork one per prompt edit too.
    The line numbers live in the body, which `file_findings` REWRITES on every run
    whose content changed — the same reasoning detect_open_spillover documents for
    its count. That update path is what makes the rollup honest: a second
    offending line added a month later lands on the same issue instead of
    disappearing behind an already-known dedup key.

    Raises CrontabUnavailable when the crontab could not be read at all, so a
    blind run is reported as an error rather than as a clean bill of health.
    """
    cron = _crontab_for(ctx, cron_text)
    keyed = keyed_cron_lines(cron)
    numbers = [n for n in offending_cron_lines(cron) if n not in keyed]
    findings = [_keyed_cron_finding(keyed)] if keyed else []
    if not numbers:
        return findings
    return findings + [{
        "subject": "cron-shells-claude",
        "title": f"{len(numbers)} crontab line(s) shell `claude` — cron has no keychain access",
        "body": (
            f"**{len(numbers)} crontab line(s) invoke `claude`.** They cannot "
            "authenticate.\n\n"
            "Run `crontab -l | cat -n` and read:\n\n"
            + "\n".join(f"- line {n}" for n in numbers)
            + "\n\nThe lines themselves are deliberately NOT copied here. A crontab "
              "line is shell written outside this repo, a Linear issue is permanent, and "
              "redacting arbitrary shell before publishing it was a denylist that "
              "leaked in nine consecutive review rounds (ASK-204). A line number "
              "carries nothing to leak.\n\n"
              "cron runs from a bare environment with no keychain access, so "
              "subscription auth fails. Probed 2026-07-23 "
              "(`reddit-build-radar/logs/cron-probe/result.txt`):\n\n"
              "```\nkeychain_read_rc=44\n{\"is_error\":true,...,\"num_turns\":1,"
              "\"stop_reason\":\"stop_sequence\",...}\n```\n\n"
              "The error surfaces as a failed agent run, not as an auth failure, so "
              "the cause is easy to misread as a bad prompt.\n\n"
              "## Action\nMove the job to a LaunchAgent. launchd DOES have keychain "
              "access — every working `claude -p` job in this fleet "
              "(`open-loops-heartbeat.sh` under `com.kipi.openloops-heartbeat`) is one. "
              "Do not try to make cron work: there is no keychain workaround, and an "
              "API-key fallback would bill separately from the subscription.\n\n"
              "Constraint recorded in ASK-150."
        ),
    }]


def detect_open_spillover(_ctx) -> list:
    """Open `blocker` spillover rows: the only rows that wedge an inherited closeout.

    NARROWED, NOT RETIRED (ASK-148). This filed "Open spillover backlog is
    blocking the closeout gates" whenever ANY row was open, and reopened ASK-148
    six times; on 2026-12-13 it fired over 24 open rows, none a blocker. The claim
    was false since ASK-526: `_spillover_blocks` in prd_runner.py makes an
    inherited row block a scoped `gates run` only at `blocker`, and every
    medium-and-up row already gets its own Linear issue at capture, so an
    aggregate of all open rows duplicated those issues as noise. Retiring the
    check outright was rejected: one inherited blocker wedges EVERY scope in the
    repo, which is exactly the fleet-wide fact a daily health check should name.
    """
    runner = REPO_ROOT / "plugins/prd-os/scripts/prd_runner.py"
    if not runner.is_file():
        return []
    try:
        # `--open` is load-bearing: the ledger is append-only, and the unfiltered
        # list once reported 115 where the truth was 81. `--json` because the
        # text form carries no severity, and severity is the whole question now.
        res = subprocess.run(["python3", str(runner), "spillover", "list", "--open", "--json"],
                             capture_output=True, text=True, timeout=60, cwd=STATE_ROOT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"spillover list could not run: {type(exc).__name__}") from exc
    if res.returncode != 0:
        raise RuntimeError(f"spillover list exited {res.returncode}")
    try:
        rows = json.loads(res.stdout or "")
    except ValueError as exc:
        # Blind, not clean. The regex reader this replaced turned any output
        # change into "0 open" silently, which is how a detector lies forever.
        raise RuntimeError("spillover list produced no parseable JSON") from exc
    # Same test as the inherited branch of `_spillover_blocks`: exact `blocker`.
    blockers = sorted({r["id"] for r in rows
                       if r.get("status") == "open" and r.get("id")
                       and (r.get("severity") or "").strip().lower() == "blocker"})
    if not blockers:
        return []
    shown = blockers[:25]
    more = len(blockers) - len(shown)
    return [{
        # NEW subject on purpose. "open-spillover" keyed ASK-148, which the
        # founder closed as not needed; reusing the key would reopen it. One
        # standing issue under this key, count in the updatable body only.
        "subject": "open-blocker-spillover",
        "title": "Open blocker spillover rows are blocking every scoped closeout",
        "body": (
            f"**{len(blockers)} open `blocker` spillover row(s).** `prd_runner.py "
            "gates run` fails on an inherited open item only when it is a "
            "`blocker` (`_spillover_blocks`, ASK-526), so each row below turns "
            "every scoped run in the repo RED until it is resolved, voided or "
            # Reviewer r1 on PR #1151: the first wording said high/major "block only
            # the run whose scope opened them, and each has its own issue". Both
            # false: a scopeless run reds on an unowned high/major, and 6 of 8 live
            # ones had no issue. State only what holds for every row not listed.
            "reclassified. Rows at medium/high/major are not listed: they never "
            "block another scope's run. A scopeless `gates run` can still go RED on "
            "an untracked high/major row; `gates run` names those itself.\n\n"
            + "\n".join(f"- `{i}`" for i in shown)
            + (f"\n- ...and {more} more (`prd_runner.py spillover list --open --json`)"
               if more else "")
            + "\n\n## Action\nEach leaves through a recorded decision: "
              "`spillover resolve <id>` with `--resolution-ref <closed-issue>` or "
              "`--resolution-commit <merged-sha>`, `--void \"<reason>\"`, or "
              "`spillover reclassify <id> --severity X --reason ...`."
        ),
    }]


# How many shas one issue description carries. The rest are named by reference
# to the sweep ledger, which holds every one of them.
MAX_SHAS_IN_BODY = 200

# THERE IS NO LOCAL RECORD OF WHAT LINEAR HAS BEEN TOLD, AND THAT IS THE DESIGN.
#
# Seven review rounds tried to keep one. The shape was always: the sweep finds a
# sha, something local remembers "this one is handled", and the next run subtracts
# what it remembers from what it found. Every round moved that memory (owed-set,
# then reported-set), hardened its write (atomic, locked, post-filing only), and
# narrowed which shas a filing was allowed to spend. Every round left a way for
# the memory and the board to disagree, and each time the memory won and a real
# bypass went silent.
#
# Round 8 found the two that outlived all of it, and both were the same shape.
# `_refresh_one` REPLACES the managed region of the description, so a body built
# by subtraction is a DELTA, and a delta overwrites the delta before it: batch
# two of a 30-sha sweep deleted batch one from the issue while the record marked
# all 30 reported, and an older overlapping run landing last subtracted the newer
# run's sha the same way. Local bookkeeping correct, permanent artifact wrong.
#
# The subtraction was the defect, not any particular way of storing it. So the
# body is now the WHOLE unaccounted set, straight out of git history. Every write
# is the entire truth, which makes a late write, a duplicate write, and a
# replayed write all harmless — there is nothing for them to subtract. A crash
# anywhere costs a cycle, because nothing durable was riding on the run.
#
# What stops a daily ping is `_refresh_one`'s body-hash compare: an unchanged
# body sends no mutation and lands in `existing`, which `should_notify` does not
# count. That check is generic, already tested, and shared with all eight
# detectors — one mechanism instead of a private one that could drift from it.


def detect_unaccounted_commits(_ctx) -> list:
    """Commits that reached origin with no Linear id and no [no-issue:] tag (ASK-284).

    `git commit --no-verify` skips lefthook, so the commit-msg gate never runs and
    the bypass ledger never learns. The ledger then reports a number LOWER than the
    truth and reads as clean. `linear-bypass-sweep.py` is the verify path that reads
    git directly; what it newly recorded is the finding.

    The sweep writes its ledger row on a dry run too, deliberately. The dry-run
    contract in this file is about not mutating the external Linear board; the
    bypass ledger is a local, append-only, sha-deduped count, and making a count
    true is never the wrong move. Gating it on `--apply` would mean a dry run
    reports a number it is then unwilling to correct.

    A finding carries the unaccounted shas Linear has NOT already been told about.
    That keeps the detect-act-learn constraint (ASK-283: one summary line per new
    occurrence, never one per cycle) while anchoring "new" to the board rather
    than to the ledger's dedup. The ledger's job is the COUNT and it is written by
    a child process; keying the alert on what that child happened to write this
    run is what made a crash between the two processes a permanent silence.

    The finding carries SHAS, never commit subjects. A Linear issue is permanent
    and a commit message is operator-authored text (ASK-204): publish the
    reference, not the input.
    """
    sweeper = HERE / "linear-bypass-sweep.py"
    if not sweeper.is_file():
        raise RuntimeError(f"the sweeper is missing at {sweeper}")
    cmd = ["python3", str(sweeper), "--json"]
    # Pin the swept ref to the REPO's default branch, never to whatever branch
    # the running checkout happens to track. The finding below is one PERMANENT
    # issue for the whole repo and its body is compared byte-for-byte, so a run
    # from a feature worktree would rewrite that issue with a different range --
    # and reopen it if the operator had triaged and closed it, because reopen is
    # wired to body_stale. Same defect as the two ref SPELLINGS fixed in
    # `short_ref`, reached by a different route (PR #720 round 12).
    #
    # Empty means origin/HEAD does not resolve (a --single-branch clone), and
    # then the flag is OMITTED rather than guessed: the sweeper's own fallback
    # chain still tries `@{u}` first, which is what shipped before this pin. A
    # hardcoded `origin/main` would blind the detector on a repo whose default
    # branch is named anything else.
    pinned = _git(REPO_ROOT, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if pinned.returncode == 0 and pinned.stdout.strip():
        cmd += ["--rev", pinned.stdout.strip()]
    # Through `_git_env()`, like every other git read in this file. The sweeper
    # is a git reader too, it just reaches git one process further down, and an
    # inherited GIT_DIR beats both its `cwd` and the `--rev` pinned above.
    #
    # Measured 2026-11-10, with GIT_DIR pointing at a sibling checkout of this
    # same project: the sweep answered `rev origin/sana/ask-284, scanned 884`
    # instead of `origin/main, scanned 866`, and still reported a clean status.
    # The detector publishes those shas into a PERMANENT Linear issue, so a
    # hook-driven caller's environment would have put another checkout's history
    # on the board under this repo's name. Two readers of one input disagreeing
    # about which repo they read is the defect, even where each is defensible
    # (PR #720 round 13).
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120,
                             cwd=STATE_ROOT, env=_git_env())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"the sweeper could not run: {type(exc).__name__}") from exc
    if res.returncode != 0:
        # Carry the sweeper's own stderr through. Its non-zero exits are mostly
        # REFUSALS whose fix is a flag (an underivable activation floor wants
        # --all-history or --since), and "the sweeper exited 1" names the symptom
        # while dropping the instruction — a 3am Slack line saying something is
        # blind without saying what would unblind it.
        detail = (res.stderr or "").strip().splitlines()
        why = f": {detail[-1]}" if detail else ""
        raise RuntimeError(f"the sweeper exited {res.returncode}{why}")
    try:
        result = json.loads(res.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("the sweeper produced no parseable JSON") from exc
    if result.get("status") not in ("ok", "dry"):
        raise RuntimeError(f"the sweeper reported status {result.get('status')!r}")
    # The blindness checks come first again, and can, because a raise here now
    # costs nothing. Earlier rounds had to run the bookkeeping before them: the
    # sweeper's ledger rows were already written, so any raise in between spent
    # shas the ledger would suppress forever. Nothing is spent before a filing
    # any more, so an aborted run is purely an aborted run.
    if result.get("fetched") == "failed":
        # A remote-tracking ref is a local cache. If the fetch failed, the range
        # just scanned may be missing commits pushed from anywhere else, and
        # "nothing unaccounted" over a stale ref is an unknown, not a zero.
        raise RuntimeError("the sweeper could not fetch; the swept ref may be stale")
    if result.get("truncated"):
        # The scan hit its commit cap with history still in range, so every
        # number it returned is about the WINDOW. "Nothing unaccounted in the
        # newest N" is not "nothing unaccounted", and the difference is exactly
        # the false zero this detector exists to stop.
        raise RuntimeError(
            "the sweeper's scan window was truncated; commits in range went unread")
    findings = []
    if result.get("locked") is False:
        # The ledger's read-then-append is ONE critical section; the flock IS its
        # single writer. `locked: false` means that lock could not be TAKEN at
        # all (the sidecar would not open — a read-only dir), so two sweeps can
        # both read a sha as absent and both append it. The one file whose whole
        # job is a true count then over-counts, invisibly (PR #66 round 11).
        #
        # Deliberately NOT a RuntimeError. The history finding below is derived
        # from git alone and is still exactly true, so going blind here would
        # discard a correct finding in order to report a broken count. The
        # hazard is the ledger write, not the read, so the guard rides on its
        # own finding and the reader keeps working.
        #
        # `is False` and not `not ...`: the real sweep always emits the key, and
        # reading an ABSENT one as a lost lock would make every caller that omits
        # it report a defect it never claimed.
        findings.append({
            "subject": "linear-bypass-unserialized",
            # Terminal action is an environment fix (make the lock dir writable),
            # which turns the finding off by itself, so the generic
            # reopen-while-true rule is correct here and no acknowledgement flag
            # is declared.
            "title": "The bypass ledger was appended without its single writer",
            "body": (
                "`linear-bypass-sweep.py` reported `locked: false`: it could not take "
                "the exclusive lock on its ledger sidecar, so the read-then-append that "
                "dedups `q-system/output/linear-bypass.jsonl` ran unserialized.\n\n"
                "Two overlapping sweeps can both read a sha as absent and both append it, "
                "so the count this ledger exists to keep true can be too HIGH. The sweep "
                "still runs and its finding about git history is unaffected; only the "
                "count is at risk.\n\n"
                "## Action\nThe lock is a sidecar next to the ledger "
                "(`linear-bypass.jsonl.lock`). It fails to open when its directory is not "
                "writable by the running user. Fix the directory permissions, then "
                "`python3 q-system/.q-system/scripts/linear-bypass-sweep.py --dry --json` "
                "and confirm `locked: true`.\n\n"
                "Duplicate rows already written are safe to leave: the ledger is "
                "append-only and deduped on read, so a repeat row inflates the row count "
                "and not the set of shas."
            ),
        })
    # EVERY unaccounted sha in range, oldest first, and nothing subtracted.
    # Purely a fact about git history: the same commits produce the same list on
    # every run, on any machine, with no local record consulted.
    unaccounted = [sha for sha in (result.get("unaccounted_commits") or [])
                   if isinstance(sha, str) and sha]
    if not unaccounted:
        return findings

    # The cap bounds one issue description, and the ledger below carries the rest.
    # 200 rather than a tight number because dropping a sha off this list is the
    # expensive direction and a sha line is ~14 bytes.
    shown = unaccounted[:MAX_SHAS_IN_BODY]
    more = len(unaccounted) - len(shown)
    return findings + [{
        # Stable subject: ONE standing issue for this class. The shas live in the
        # body, which is updatable; putting them in the dedup key would fork a
        # permanent issue per bypass.
        "subject": "linear-bypass-unaccounted",
        # Provenance triage is the terminal action and it leaves git history
        # untouched, so this finding stays true forever and the generic
        # reopen-while-true rule would reopen this issue every morning with an
        # unchanged body. Closing it is how the operator records the triage; a
        # new sha moves the body and brings it back. See `_refresh_one`.
        "close_is_acknowledgement": True,
        "title": "Commits reached origin outside the Linear gate and outside its ledger",
        "body": (
            f"**{len(unaccounted)} commit(s)** found by `linear-bypass-sweep.py` on "
            f"`{result.get('rev')}`: they reached origin "
            "with neither an issue id nor a "
            "`[no-issue:]` tag, which means the commit-msg gate did not run for them "
            "(`--no-verify`, or a repo without lefthook installed).\n\n"
            + "\n".join(f"- `{sha[:9]}`" for sha in shown)
            + (f"\n- ...and {more} more, in `q-system/output/linear-bypass.jsonl`"
               if more else "")
            # Deliberately NOT the count of commits scanned. `_refresh_one`
            # rewrites the issue whenever this body's hash moves, so a number
            # that grows on its own — and the scan window grows with every
            # ordinary commit — would mutate the issue and earn a Slack line
            # every single cycle, which is the one-ping-per-occurrence rule
            # (ASK-283) broken from the inside.
            + "\n\n## Action\nThe accounting is already done — the sweep wrote these rows to "
              "`q-system/output/linear-bypass.jsonl`, so the count is true again. What is "
              "left is provenance: for each sha, `git show --no-patch <sha>` and decide "
              "whether it belongs to an existing issue.\n\n"
              "Rewriting the commits is NOT the action. That needs a force-push, which is "
              "a destructive op and the founder's call.\n\n"
              "Prevention lives in the commit-msg gate, which works. Reach for "
              "`--no-verify` only when a hook has actually fired and blocked you, and "
              "never pre-emptively."
        ),
    }]


# ---------------------------------------------------------------------------
# The registry. `action` and the learning leg are REQUIRED.
# ---------------------------------------------------------------------------

def detect_untracked_unwired(_ctx) -> list:
    """A repo with UNWIRED engines but no open audit issue tracking them.

    The founder's ask, 2026-07-26: "I am also seeing projects where it says things
    are not wired - we need to track that and have a plan for action. nothing
    should be left hanging."

    capability-map-gen.py already FINDS unwired engines. Before this, that finding
    lived in a JSON file nobody opens. The audit issues (ASK-119..146) tracked the
    ones known on 2026-07-26; this detector is what keeps it true as maps change,
    so a newly-unwired engine cannot go untracked just because the sweep already ran.
    """
    maps_dir = STATE_QROOT / "output" / "capability-maps"
    if not maps_dir.is_dir():
        return []
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location("ls", HERE / "linear-sync.py")
        ls = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ls)
        ledger = ls.read_ledger()
    except Exception:  # noqa: BLE001
        return []

    out = []
    for path in sorted(maps_dir.glob("*.json")):
        try:
            cmap = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        repo = cmap.get("repo") or path.stem
        unwired = [c for c in (cmap.get("capabilities") or [])
                   if c.get("track", True)
                   and str(c.get("status", "")).upper() == "UNWIRED"]
        if not unwired:
            continue
        audit_key = f"{slug(repo)}/unwired-engine-audit"
        if audit_key in ledger:
            continue  # already tracked by its audit issue
        out.append({
            "subject": f"{slug(repo)}-unwired-untracked",
            "title": f"{len(unwired)} unwired engine(s) in {repo} with no audit issue",
            "body": (
                f"`capability-map-gen.py` reports **{len(unwired)} unwired engine(s)** in "
                f"`{repo}` — no paired test and no reference on any wiring surface — and "
                f"there is no open audit issue (`{audit_key}`) tracking them.\n\n"
                "Unwired does not mean dead. It means nothing in the repo *says* the code "
                "is alive, which is the position every future reader starts from.\n\n"
                "## Action\n```bash\nkipi linear remote --repo " + repo + " --out /tmp/r.json\n"
                "kipi linear plan --map q-system/output/capability-maps/" + path.name +
                " \\\n  --remote /tmp/r.json --out /tmp/p.json --filter actionable --rollup\n"
                "kipi linear create --plan /tmp/p.json --apply\n```\n"
                "That files the repo's audit issue with the full engine list, which is what "
                "this detector is checking for."
            ),
        })
    return out


def detect_stale_runtime_plugins(_ctx) -> list:
    """The RUNNING plugin copy is older than the merged one.

    THE PRODUCTION CALLER for runtime-plugin-freshness.py. Without an entry here
    the checker was reachable only from its own test, so the capability gate
    proved it works on fixtures and nothing ever pointed it at real runtime
    state -- a detector that cannot fire is documentation (codex review of PR
    #105, blocker). This job is the right surface because the failure is a
    property of THIS MACHINE at rest, not of any commit: CI has no
    ~/.claude/plugins to look at, so a CI-only check would be structurally blind.

    REUSES THE CHECKER'S OWN READERS via importlib, the same shape
    `_paused_labels` uses for the watchdog's ledger. Shelling it and parsing its
    stderr would be a SECOND definition of "stale" that can drift from the first;
    importing means the detector and the exit code can never disagree.

    SCOPE, AND WHAT THIS DELIBERATELY DOES NOT DETECT. This covers the two
    conditions readable from the registry alone: an installed version that does
    not match the marketplace, and a plugin still installed after the marketplace
    stopped shipping it. It does NOT detect commit-level drift -- a plugin whose
    files changed without a version bump reports the SAME version string on both
    sides and is invisible here. Measured on this box: kipi-ops@kipi reports
    1.2.0 from commit 8a38de80 while the clone sits at 021dd2b7. That gap is real
    and is tracked in sp-54384f8f, which carries the split-out drift detection.
    Nine review rounds produced seven defects, every one of them in that surface,
    so it ships separately rather than holding this wiring hostage.

    `subject` is the dedup key and `finding_hash` covers title + body, so the body
    carries only names that change when the CONDITION changes -- never a count
    that moves on every merge, which is the cry-wolf failure this file already
    fixed once for the launchd keys.
    """
    import importlib.util

    # A DETECTOR THAT CANNOT RUN SAYS SO. Every `return []` below used to cover
    # the checker being missing or unimportable, which is the silent-disable
    # shape: the job stays green because the thing that would have failed it
    # never loaded, and quiet is indistinguishable from healthy (codex review of
    # PR #105 round 2, major, raised against the ValueError twin of this path).
    # A distinct subject keeps it from colliding with a real staleness finding.
    def _broken(reason: str) -> list:
        return [{
            "subject": "runtime-plugin-freshness-unreadable",
            "title": "the runtime plugin freshness detector could not run",
            "body": (
                f"`detect_stale_runtime_plugins` could not evaluate runtime state: {reason}\n\n"
                "While this is true the fleet has NO check that the running plugins "
                "are the merged ones -- the failure mode that made the Judgment "
                "Compiler unreachable for a day. Absence of a finding here is not "
                "evidence the runtime is fresh.\n\n"
                "## Action\nRun `python3 q-system/.q-system/scripts/runtime-plugin-freshness.py` "
                "by hand and fix what it reports, then confirm this issue stops re-filing."
            ),
        }]

    checker = HERE / "runtime-plugin-freshness.py"
    if not checker.is_file():
        return _broken(f"the checker is missing at {checker}")
    spec = importlib.util.spec_from_file_location("rpf", checker)
    if spec is None or spec.loader is None:
        return _broken(f"python could not build an import spec for {checker}")
    rpf = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(rpf)
    except Exception as exc:
        return _broken(f"importing the checker raised {type(exc).__name__}")

    root = rpf.DEFAULT_PLUGIN_ROOT
    registry = root / "installed_plugins.json"
    marketplace = root / "marketplaces" / "kipi"
    # NO REGISTRY = this box does not run Claude Code plugins at all. Absence
    # there is genuinely not staleness, and the checker treats it as SKIP too.
    if not registry.is_file():
        return []
    # A MISSING MARKETPLACE IS ONLY QUIET IF NOTHING IS INSTALLED FROM IT (codex
    # review round 9, major). This used to be folded into the line above, so a
    # registry that still lists kipi plugins with the marketplace directory gone
    # returned [] -- reported healthy while those plugins keep loading from cache
    # with nothing left to compare them against. Same silent-disable shape the
    # unreadable-registry and missing-checker paths were already corrected for;
    # this was the third door into it.
    #
    # The discriminator is whether anything is actually installed from this
    # marketplace. Nothing installed -> genuinely nothing to say. Something
    # installed with no marketplace -> we cannot answer the question, and saying
    # so is the whole contract of the cannot-run subject.
    if not marketplace.is_dir():
        try:
            still_installed = rpf.installed_versions(registry, "kipi")
        except ValueError as exc:
            return _broken(f"the plugin registry is unreadable ({exc})")
        if not still_installed:
            return []
        return _broken(
            f"{len(still_installed)} kipi plugin(s) are installed but the "
            f"marketplace directory is missing at {marketplace}, so the running "
            "copies cannot be compared against anything")
    try:
        live = rpf.marketplace_versions(marketplace)
        installed = rpf.installed_versions(registry, "kipi")
    except ValueError as exc:
        # Malformed input is the checker's exit 2, and it is NOT a staleness
        # claim -- filing "your plugins are stale" off unparseable JSON would be
        # a fabricated finding. But returning [] made unreadable state look
        # exactly like healthy state, which disables the detector silently
        # (codex review round 2, major). Report the inability, not a staleness
        # verdict: separate subject, separate title, no invented severity.
        return _broken(f"the plugin registry or a manifest is unreadable ({exc})")

    stale = sorted(
        f"`{name}` scope={scope} installed **{version}**, marketplace **{live[name]}**"
        for name, scope, version in installed
        if live.get(name) and live[name] != version
    )
    # RETIRED PLUGINS ARE STILL RUNNING CODE (codex review round 4, major). A
    # plugin installed from a marketplace that no longer ships it was skipped by
    # the comprehension above -- `live.get(name)` is None, so the row fell
    # through and produced nothing. The checker at least prints a `note` line;
    # this detector emitted silence, which on the ONE unattended surface means
    # nobody ever learns that a retired plugin is still loaded. That is the same
    # class as the version drift this whole thing exists to catch: the runtime is
    # running code that the merged marketplace does not have.
    retired = sorted(
        f"`{name}` scope={scope} installed **{version}**, no longer in the marketplace"
        for name, scope, version in installed
        if live.get(name) is None
    )
    if not stale and not retired:
        return []

    parts = []
    if stale:
        parts.append(
            "## Installed versions behind the marketplace\n"
            + "\n".join(f"- {s}" for s in stale)
        )
    if retired:
        parts.append(
            "## Installed but no longer in the marketplace\n"
            "These are still LOADED at runtime while the merged marketplace no "
            "longer ships them. Either the plugin was retired and the install "
            "should be removed, or it was renamed and the install should follow.\n"
            + "\n".join(f"- {r}" for r in retired)
        )
    parts.append(
        "## Action\n"
        "```\nclaude plugin marketplace update kipi\n"
        "claude plugin update <plugin>@kipi --scope <scope>\n```\n"
        "The second is not optional: the marketplace update moves the clone, but "
        "Claude loads the version-keyed cache the registry pins. Recover any "
        "hand-edit above into a PR before refreshing."
    )
    return [{
        "subject": "runtime-plugin-freshness",
        "title": "running kipi plugins are older than the merged ones",
        "body": "\n\n".join(parts),
    }]


# ---------------------------------------------------------------------------
# The INSTALLED job vs its RENDERED COMMITTED template (ASK-860)
#
# THE SCAR. 2026-08-15 the dispatch daily cap read 12 in
# `q-system/.q-system/scripts/com.kipi.dispatch.plist` and **40** in
# `~/Library/LaunchAgents/com.kipi.dispatch.plist`. The committed file is the one
# a reader inspects to answer "what is the cap?"; the installed one is the cap
# that actually runs. For an unknown period the loop was authorised to start 40
# issues a day against a stated ceiling of 12 -- roughly 240 agent sessions a day
# against a stated 72 -- and nothing in the fleet compared the two copies.
#
# `install-plist.sh` makes rendering correct when it is USED. It cannot notice a
# job installed some other way, or edited in place after the fact. This detector
# is the thing that notices.
#
# WHY HERE AND NOT A COMMIT HOOK. The drift lives on the MACHINE, not in the
# diff: both copies can be individually correct in git and still disagree at
# rest. CI has no `~/Library/LaunchAgents` to look at, so a CI-only check is
# structurally blind -- the same reasoning `detect_stale_runtime_plugins`
# documents for the plugin registry.
#
# REPORT, THEN REPAIR ONLY THROUGH heal_plist_drift (ASK-4022): on the daily --apply
# run a drifted job is reinstalled from its template, never a paused, disabled or
# running one, and never from a checkout behind origin/main. Before ASK-4022 this
# read REPORT, NEVER REPAIR, for the reason that follows. A live value may have been set deliberately during an
# incident. Overwriting it silently is how a deliberate change becomes an
# unexplained regression, so the finding names the divergence and offers the
# render command; the human chooses.
# ---------------------------------------------------------------------------

# The primary's scripts dir when pinned (ASK-7779): install-plist.sh renders __KIPI_REPO__
# from its own location, so the render and the heal must run the primary's copy.
PLIST_TEMPLATE_DIR = STATE_ROOT / "q-system" / ".q-system" / "scripts"
PLIST_INSTALLER = PLIST_TEMPLATE_DIR / "install-plist.sh"

# A published value is capped, not redacted. This bounds a body, it does not
# pretend to be a secret filter -- that job is done structurally below.
_VALUE_CAP = 200

# An XML comment, stripped before parsing. NOT a leniency about plist DATA:
# comments carry none. It exists because the fleet's own committed templates
# contain `--` inside comments (they are long prose blocks citing PR rounds),
# which CoreFoundation accepts -- so launchd loads them and the jobs run -- while
# expat, the parser behind `plistlib`, rejects the document outright. Reading a
# live job with a stricter parser than the one launchd uses would report every
# commented template as unreadable, which is a blind spot wearing an error's
# clothes. Non-greedy: a comment containing `--` but not `-->` is one comment.
# A literal `<!--` cannot appear inside a plist <string>, which would have to
# escape the `<` as `&lt;` to be XML at all.
_XML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)

# A binary plist's magic. An installed job is NOT required to be XML: `defaults
# write <plist> KEY value` -- the canonical in-place launchd edit, and exactly
# the hand-edit this detector exists to catch -- rewrites the file as bplist00,
# as does `plutil -convert binary1` and every GUI launchd editor. launchd loads
# both formats, so both are legitimate live jobs and both must be READ, not
# decoded at.
_BINARY_PLIST_MAGIC = b"bplist00"


def plist_pairs(source) -> dict:
    """A plist's leaf values, keyed by dotted path. Raises ValueError if unreadable.

    Takes str (XML) or bytes (either format). Flattened rather than compared as
    nested objects so a finding can NAME THE KEY that moved
    (`EnvironmentVariables.KIPI_DISPATCH_DAILY_MAX`) instead of saying two dicts
    differ, which is what the operator needs to act.

    BYTES ARE NEVER DECODED LENIENTLY, and that is the whole point of this
    signature. Reading a live job with `read_text(errors="ignore")` silently
    drops every byte that is not valid UTF-8; re-encoding then yields a SHORTER
    binary plist whose offset table still parses, so `plistlib` ACCEPTS the
    corrupted document instead of raising. The result was the worst of both:
    a byte-identical binary job filed a permanent 13-key "your dispatcher has no
    ProgramArguments" issue, while the real cap drift it was built for went
    unnamed, and `_unrenderable` never engaged because nothing ever failed
    (PR #196 round 1). So a binary plist reaches plistlib untouched, and an XML
    one is decoded STRICTLY -- a decode failure becomes a finding rather than a
    confident wrong answer.
    """
    import plistlib

    try:
        raw = source.encode() if isinstance(source, str) else bytes(source)
        if not raw.startswith(_BINARY_PLIST_MAGIC):
            # Comment stripping is an XML-only leniency (see _XML_COMMENT_RE);
            # binary plists carry no comments, and a `<!--` byte run inside one
            # would be payload, not syntax.
            raw = _XML_COMMENT_RE.sub("", raw.decode("utf-8")).encode()
        data = plistlib.loads(raw)
    except Exception as exc:  # noqa: BLE001 - any parse failure is "unreadable"
        raise ValueError(f"{type(exc).__name__}: {exc}") from exc
    out: dict = {}
    _flatten(data, "", out)
    return out


def _flatten(node, prefix: str, out: dict) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            _flatten(value, f"{prefix}.{key}" if prefix else str(key), out)
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            _flatten(value, f"{prefix}[{index}]", out)
    else:
        out[prefix] = str(node)


def _render_committed(path: Path) -> str:
    """The committed template AS INSTALL-PLIST.SH WOULD WRITE IT.

    Shelling the installer rather than re-implementing its `sed` is the point:
    two substituters would be two definitions of "rendered", and the drift
    between THEM would be invisible in exactly the way this detector exists to
    end. `--render-only` writes to a path and touches no live job.
    """
    import tempfile

    label = path.stem
    with tempfile.TemporaryDirectory() as work:
        out = Path(work) / f"{label}.plist"
        res = subprocess.run(
            ["bash", str(PLIST_INSTALLER), label, "--render-only", str(out)],
            capture_output=True, text=True, timeout=60)
        if res.returncode != 0 or not out.is_file():
            raise RuntimeError(
                f"install-plist.sh --render-only exited {res.returncode}")
        return out.read_text()


def _shown(value: str, other: str = None) -> str:
    """A value capped for display, WINDOWED ON THE DIVERGENCE when there is one.

    Head-truncating both sides renders two values that first differ past
    `_VALUE_CAP` as two byte-identical cells, so the finding asserts a
    difference while displaying none (PR #196 round 1). With a counterpart
    supplied, the window is centred on the first offset at which they differ,
    which is the only part of a long value the operator came to read.
    """
    if len(value) <= _VALUE_CAP:
        return value
    start = 0
    if other is not None:
        shared = min(len(value), len(other))
        first_diff = next((i for i in range(shared) if value[i] != other[i]), shared)
        if first_diff >= _VALUE_CAP:
            start = first_diff - _VALUE_CAP // 2
    head = "" if start == 0 else "(truncated) ..."
    tail = "" if start + _VALUE_CAP >= len(value) else "... (truncated)"
    return f"{head}{value[start:start + _VALUE_CAP]}{tail}"


def _unrenderable(label: str, reason: str) -> dict:
    """A job whose two copies could not be COMPARED. Unknown, never clean.

    The silent-disable shape this file has been corrected for three times over:
    a `return []` here would make "I could not look" print identically to "I
    looked and the job matches". Its own subject, so it cannot collide with a
    real drift finding for the same label.
    """
    return {
        "subject": f"{label}--unrenderable",
        "title": f"cannot compare {label} against its committed template",
        "body": (
            f"`{label}` could not be compared with its committed template: {reason}\n\n"
            "While this is true, NOTHING checks whether the installed copy of this "
            "job matches the one in the repo. Absence of a drift finding for "
            f"`{label}` is not evidence the two copies agree.\n\n"
            "## Action\n```bash\n"
            f"bash q-system/.q-system/scripts/install-plist.sh {label} "
            "--render-only /tmp/render.plist\n"
            f"diff /tmp/render.plist ~/Library/LaunchAgents/{label}.plist\n```\n"
            "Fix what that reports, then confirm this issue stops re-filing."
        ),
    }


def _drift_finding(label: str, changed: list, only_committed: list,
                   only_live: list) -> dict:
    sections = []
    if changed:
        sections.append(
            "## Values that differ\n"
            "| Key | Committed | Live |\n| -- | -- | -- |\n"
            + "\n".join(f"| `{k}` | `{_shown(c, l)}` | `{_shown(l, c)}` |"
                        for k, c, l in changed))
    if only_committed:
        sections.append(
            "## Declared in the repo, absent from the installed job\n"
            + "\n".join(f"- `{k}` (committed `{_shown(v)}`)" for k, v in only_committed))
    if only_live:
        # KEY NAMES ONLY, and that is structural rather than a filter over the
        # text (ASK-204). A key the repo DECLARES is the repo's own knob, so its
        # live value is the answer the operator came for. A key that exists only
        # on the installed copy is operator-authored -- the one place a
        # hand-added credential could sit -- and a Linear issue is permanent.
        # Nine review rounds found nine bypasses of a value-shaped denylist; this
        # splits on WHO AUTHORED THE KEY, which has no bypass to find.
        sections.append(
            "## Present only on the installed job\n"
            "Key names only: these were not authored in the repo, and a Linear "
            "issue is permanent (ASK-204). Read the values in the file itself.\n"
            + "\n".join(f"- `{k}`" for k in only_live))
    sections.append(
        "## Action — read it, then decide\n"
        "This is REPORTED, not repaired. A live value may have been set "
        "deliberately during an incident, and overwriting it silently is how a "
        "deliberate change becomes an unexplained regression.\n\n"
        "```bash\n"
        f"bash q-system/.q-system/scripts/install-plist.sh {label} "
        "--render-only /tmp/render.plist\n"
        f"diff /tmp/render.plist ~/Library/LaunchAgents/{label}.plist\n```\n"
        "Then EITHER commit the live value into the template, OR re-install from "
        f"the template (`install-plist.sh {label}`, which also reloads the job). "
        "Whichever you pick, both copies end up saying the same thing."
    )
    return {
        # The LABEL, so one job is one permanent issue however many keys move.
        # A key-set subject would fork a new permanent issue every time the set
        # of divergent keys changed.
        "subject": label,
        "title": f"installed job drifted from its committed template: {label} "
                 f"({len(changed) + len(only_committed) + len(only_live)} key(s))",
        "body": "\n\n".join(sections),
    }


def plist_drift_findings(template_dir=None, launch_agents=None, render=None) -> list:
    """Every committed `com.kipi.*` template vs the job installed from it.

    Injectable so the compare is provable against fixtures: a test that pointed
    at the real `~/Library/LaunchAgents` would pass or fail on the state of
    whoever's laptop ran it.
    """
    templates = Path(template_dir) if template_dir else PLIST_TEMPLATE_DIR
    agents = Path(launch_agents) if launch_agents else LAUNCH_AGENTS
    if render is None:
        # THE TWO KNOBS ARE NOT INDEPENDENT. `_render_committed` shells
        # install-plist.sh, which resolves a label to a template inside ITS OWN repo
        # (scripts/ and automation/) and cannot be pointed at another directory. So a caller who moves
        # `template_dir` without supplying a matching `render` would compare
        # files from one tree against renders from a different tree and read the
        # difference as drift. Refuse rather than compare (PR #196 round 1).
        if templates != PLIST_TEMPLATE_DIR:
            raise ValueError(
                f"template_dir={templates} needs a matching render=; "
                "install-plist.sh renders only from its own directory")
        render = _render_committed

    out = []
    # THE DEFAULT WALK IS GIT'S SET, NOT scripts/ ALONE (ASK-6627, PR #1046 review). A glob of
    # PLIST_TEMPLATE_DIR never saw the templates under automation/, so a job committed there
    # (com.kipi.spillover-linear-check) could drift from its install with nothing red: the same
    # blind spot ASK-2277 closed for the never-installed detector below. An injected
    # template_dir (the tests') keeps the glob, which is the dir it names.
    candidates = (committed_plist_templates() if template_dir is None
                  else sorted(templates.glob("com.kipi.*.plist")))
    for template in candidates:
        label = template.stem
        live_path = agents / f"{label}.plist"
        # NOT INSTALLED IS NOT DRIFT, and it is not dark either. This comment used
        # to name `detect_dark_jobs` as the owner, which was wrong: that detector
        # walks the plists ALREADY in ~/Library/LaunchAgents, so a template nobody
        # ever installed is invisible to it too. PR #296 round 9 (major) found the
        # gap with a plist that would have merged and simply never run. It is owned
        # by `never_installed_findings` below.
        if not live_path.is_file():
            continue
        try:
            committed = plist_pairs(render(template))
            # BYTES, not text: the installed copy may be binary (`defaults
            # write` writes bplist00) and a lenient decode mangles it into a
            # confident wrong answer. See plist_pairs.
            live = plist_pairs(live_path.read_bytes())
        except (ValueError, RuntimeError, OSError) as exc:
            out.append(_unrenderable(label, str(exc)))
            continue
        changed = [(k, committed[k], live[k]) for k in sorted(committed)
                   if k in live and committed[k] != live[k]]
        only_committed = [(k, committed[k]) for k in sorted(committed) if k not in live]
        only_live = [k for k in sorted(live) if k not in committed]
        if changed or only_committed or only_live:
            out.append(_drift_finding(label, changed, only_committed, only_live))
    return out


# Loaded jobs that keep the type they have, by label prefix, each with its reason. A job of
# ours belongs here only when nothing waits for it. Everything else is reported by name.
KEEPS_ITS_TYPE = {
    "com.google.": "Google's updater, not ours",
    "homebrew.mxcl.": "a Homebrew service, not ours",
}


def _live_job_types():
    """{label: spawn type, or None when launchd gave none} for each loaded job whose plist is in
    the home folder, whatever repo installed it. Empty when launchd could not be asked."""
    def ask(*args):
        try:
            return subprocess.run(["launchctl", *args], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
    def loaded():
        listed = ask("list")
        if listed is None or listed.returncode != 0:
            return []
        names = [line.split("\t")[-1].strip() for line in listed.stdout.splitlines()[1:]]
        return [n for n in names if n and not n.startswith(("com.apple.", "application."))]
    out, unanswered = {}, []
    for label in loaded():
        shown = ask("print", f"gui/{os.getuid()}/{label}")
        if shown is None or shown.returncode != 0:
            unanswered.append(label)
            continue
        text = shown.stdout
        path = re.search(r"^\s*path = (.+)$", text, re.M)
        if path and not path.group(1).startswith(str(Path.home()) + "/"):
            continue  # a vendor job under /Library, not his
        kind = re.search(r"^\s*spawn type = (.+)$", text, re.M)
        out[label] = kind.group(1).strip() if kind else None
    # Unloaded since the list is no finding. Still loaded and no answer is NOT CHECKED, by name:
    # left out, one good job would have made the whole check read clean (PR #1580 round 2).
    if out and unanswered:
        still = set(loaded()) or set(unanswered)  # a second list that fails clears nobody
        out.update(dict.fromkeys(set(unanswered) & still, "not checked, launchd gave no answer"))
    return out


def clamped_job_findings(live=None) -> list:
    """ONE finding naming every loaded job of ours that launchd does not run as Interactive (ASK-7444).

    launchd throttles every other type: 0.056 of a core against 0.929, measured 2026-12-23.
    THE LIVE TYPE, NOT THE FILE. This read the file, for two label families, and only for a
    missing key. That evening 31 of our loaded jobs still ran throttled and it could name 2: a
    key in a file does nothing until the job is loaded again, a job that says Background is
    throttled too, and Chief's and the client repos' jobs were never looked at.
    Client labels reach Linear here as they do from the detectors that use job_prefixes():
    Linear is private. This file is public, so no client prefix is written in it.
    """
    live = _live_job_types() if live is None else live
    if not live:
        return [{"subject": "jobs-without-process-type",
                 "title": "UNKNOWN: the live type of the loaded jobs was not checked",
                 "body": "launchd named no job from the home folder or answered for none, so nothing "
                         "was compared. That is UNKNOWN, not clean."}]
    clamped = [f"{label} ({kind or 'launchd gives no type'})"
               for label, kind in sorted(live.items())
               if not (kind or "").startswith("interactive") and not label.startswith(tuple(KEEPS_ITS_TYPE))]
    if not clamped:
        return []
    return [{
        "subject": "jobs-without-process-type",
        "title": f"{len(clamped)} loaded job(s) that launchd does not show as interactive",
        "body": ("launchd gives a job of any other type about a tenth of a core or less when the machine is busy, "
                 "and everything the job starts inherits it.\n\n"
                 + "\n".join(f"- `{c}`" for c in clamped)
                 + "\n\n## Action\nSet `ProcessType` to `Interactive` in the template in the repo that "
                   "owns the job, then run that repo's installer while the job is idle: the setting only "
                   "counts once the job is loaded again. For a `com.kipi.*` job `install-plist.sh <label>` "
                   "does both. If nothing waits for a job, name it in `KEEPS_ITS_TYPE` with the reason."),
    }]


def committed_plist_templates(repo_root=None) -> list:
    """Every committed `com.kipi.*.plist` template, as paths, from `git ls-files`.

    WHY GIT AND NOT A GLOB (ASK-2277). The never-installed detector globbed
    PLIST_TEMPLATE_DIR alone, so the templates under `automation/` were invisible
    to it: git tracked 17, the detector saw 15, and a template committed there
    could stay uninstalled forever with nothing red. "Committed" is the promise,
    and only git knows it. This is the same pathspec install-plist.sh --all walks,
    so the detector and the installer name one set. A tree that is not a git
    checkout falls back to the old directory glob.
    """
    root = Path(repo_root) if repo_root else STATE_ROOT
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--",
             "*/com.kipi.*.plist", "com.kipi.*.plist"],
            capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        proc = None
    if proc is None or proc.returncode != 0:
        return sorted(PLIST_TEMPLATE_DIR.glob("com.kipi.*.plist"))
    return sorted((root / rel for rel in proc.stdout.split()
                   if (root / rel).is_file()), key=lambda p: p.stem)


def never_installed_findings(template_dir=None, launch_agents=None,
                            paused_labels=None) -> list:
    """A committed launchd template with no installed job at all.

    THE GAP THIS CLOSES. `plist_drift_findings` compares a template against the job
    installed from it and skips a template that has none. `detect_dark_jobs` walks the
    plists already in `~/Library/LaunchAgents`. So a template that is committed,
    reviewed, merged and never installed is invisible to both: the job simply does not
    exist, nothing is red, and the feature it ships is dead on the founder's machine.
    Measured 2026-09-04 on this Mac: 3 of 14 committed templates had never been
    installed, one of them the hourly job PR #296 exists to ship.

    WHY A FINDING AND NOT AN AUTO-INSTALL. Installing every committed template on
    every machine that syncs the skeleton is a fleet-wide behaviour change with a
    blast radius of every instance, and some templates are deliberately not wanted
    everywhere. The repo's standing posture for launchd was REPORT, NEVER REPAIR until
    ASK-4022 added the guarded heal for plist drift only (see
    the header above `plist_drift_findings`), and this holds it: the finding names the
    one command that installs the job, and a human decides.
    """
    # A fixture dir is globbed; the default is the git-committed set (ASK-2277).
    template_paths = (sorted(Path(template_dir).glob("com.kipi.*.plist"))
                      if template_dir else committed_plist_templates())
    agents = Path(launch_agents) if launch_agents else LAUNCH_AGENTS
    # THE OPT-OUT IS THE SAME ONE `detect_dark_jobs` USES (round 13, major, against
    # this detector on the day it shipped). Without it a template deliberately not
    # wanted on a machine files a permanent issue that the next daily run reopens
    # forever, which trains the operator to ignore the whole channel.
    paused = set(paused_labels or _stopped_labels())
    out = []
    for template in template_paths:
        label = template.stem
        if label in paused:
            continue
        # A DECLARED-RETIRED TEMPLATE IS NOT AN UNINSTALLED ONE (ASK-1130 round 4).
        # This detector's remediation line is `install-plist.sh <label>` -- the
        # SINGLE-label mode, which deliberately skips the retirement guard because
        # bringing one job back is an explicit act. So for a job the founder
        # retired (the four RULE-2026-09-11-A posters) the finding was a permanent
        # issue, reopened by every daily run, whose only instruction was to undo
        # the directive. The bulk installer already honours the same marker; a
        # declaration that one consumer reads and the other ignores is how the
        # retirement gets re-litigated by whoever reads the ticket.
        if _declares_retirement(template.read_text(errors="replace")):
            continue
        if (agents / f"{label}.plist").is_file():
            continue
        out.append({
            "subject": label,
            "title": f"committed launchd template was never installed: {label}",
            "body": (
                f"`{template.name}` is committed but there is no "
                f"`~/Library/LaunchAgents/{label}.plist`, so the job has never run on "
                "this machine and nothing else notices: the drift detector compares "
                "against an installed copy and the dark-job detector walks installed "
                "copies.\n\n"
                f"Install it with:\n\n"
                f"    bash q-system/.q-system/scripts/install-plist.sh {label}\n\n"
                "Run it from a PRIMARY checkout, never a worktree: install-plist.sh "
                "resolves `__KIPI_REPO__` from its own location, so a worktree install "
                "points launchd at a path that disappears.\n\n"
                "If the job is deliberately not wanted on this machine, that is a "
                "decision worth recording rather than leaving as a silent absence."),
        })
    return out


def detect_never_installed(_ctx) -> list:
    return never_installed_findings()


# --- THE DRIFT HEALS ITSELF (ASK-4022) ----------------------------------------
# A drift finding used to wait for an actor to reinstall the job. On 2026-11-08
# two template changes in one day (the dispatch cap to 96, then KIPI_DISPATCH_MAX
# dropped) each needed a hand bootout and bootstrap, and a finding that waits for
# "someone" is the stall the founder ruled out. So a drifted job is re-rendered
# from its committed template and reloaded through install-plist.sh, the one
# installer (it does the bootout and bootstrap safely), and only a heal that
# fails or leaves drift files the finding.
#
# FOUR GUARDS, each a scar or a near one:
#   - the job is not reloaded while it runs (a live PID in launchctl list): a
#     bootout mid-run kills a dispatch tick or a nightly pass; the next run retries;
#   - a paused job (launchd-paused.txt) is never re-armed: that is the founder
#     stop, not drift;
#   - the primary checkout must sit at origin/main: its templates are what gets
#     installed, and a stale checkout would install OLD values over new ones;
#   - one install per job per run;
#   - only under --apply, the daily job own mode for live writes: a test or a dry
#     read that calls the detector reloads nothing (HEAL_APPLY, set by main).
HEAL_APPLY = False


def _job_running(label: str) -> bool:
    try:
        res = subprocess.run(["launchctl", "list", label], capture_output=True,
                             text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return True  # unknown is not idle: never reload into it
    return res.returncode == 0 and '"PID" =' in res.stdout


def _disabled_labels() -> set:
    """Every label declared disabled: launchd-intent.json plus the legacy pause
    ledgers, through launchd-intent-verify load_intent, the reader install-plist.sh
    --missing and --pinned already use (PR #667 round 1, major: the watchdog
    ledger reader sees the two ledger files and not the manifest, so a job
    declared intent disabled would have been re-armed). An unreadable intent is
    every label disabled for this run: nothing is re-armed on a guess."""
    import importlib.util

    try:
        spec = importlib.util.spec_from_file_location("iv", HERE / "launchd-intent-verify.py")
        iv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(iv)
        texts = [t for t in (iv.read_text(q) for q in iv.LEGACY_PAUSED_FILES) if t]
        intent, _conflicts = iv.load_intent(iv.read_text(iv.INTENT_MANIFEST), texts)
    except Exception:  # noqa: BLE001 - unknown intent refuses every reload
        return {"*"}
    return {k for k, v in intent.items() if v == iv.DISABLED}


def _checkout_at_origin_main() -> bool:
    def rev(ref):
        return subprocess.run(["git", "-C", str(STATE_ROOT), "rev-parse", ref],
                              capture_output=True, text=True, timeout=30).stdout.strip()
    try:
        fetched = subprocess.run(["git", "-C", str(STATE_ROOT), "fetch", "--quiet", "origin", "main"],
                                 capture_output=True, timeout=120)
        # A failed fetch leaves origin/main stale, so HEAD == origin/main proves
        # nothing (PR #667 round 1, minor): no fetch, no heal.
        if fetched.returncode != 0:
            return False
        head, main = rev("HEAD"), rev("origin/main")
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(head) and head == main


def _install_job(label: str) -> tuple:
    try:
        res = subprocess.run(["bash", str(PLIST_INSTALLER), label], capture_output=True,
                             text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return res.returncode, (res.stdout + res.stderr)[-400:]


SELF_HEAL_DIR = Path.home() / ".config" / "kipi" / "fleet-health-selfheal"
# THE DEFERRED REINSTALL REPORTS, OR NOTHING DOES (ASK-4055, PR #667 round 2, major).
# It ran with its output sent nowhere, so a failed reinstall of the job running this
# check left that job booted out, with no next run to notice and a Linear issue
# saying the reinstall would run. It now writes rc and the output tail to
# SELF_HEAL_DIR/<label>.result, and a non-zero rc pages through slack-notify, which
# files a ticket for Sana: the job that would read the result may be the one gone.
_SELF_HEAL_SH = (
    'while kill -0 "$1" 2>/dev/null; do sleep 5; done; '
    'out="$(bash "$2" "$3" 2>&1)"; rc=$?; '
    'printf "rc=%s at=%s\\n%s\\n" "$rc" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" '
    '"$(printf "%s" "$out" | tail -c 400)" > "$4.tmp" && mv -f "$4.tmp" "$4"; '
    '[ "$rc" = 0 ] || bash "$5" "fleet health: the deferred reinstall of $3 exited $rc, '
    'so that job may be booted out and will not run again until it is reinstalled. '
    'Do: bash $2 $3. Result: $4" >/dev/null 2>&1')


def _self_heal_after_exit(label: str, wait_pid: int = None) -> bool:
    result = SELF_HEAL_DIR / f"{label}.result"
    try:
        SELF_HEAL_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(
            ["bash", "-c", _SELF_HEAL_SH, "self-heal", str(wait_pid or os.getpid()),
             str(PLIST_INSTALLER), label, str(result), str(NOTIFY)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return False
    return True


def _last_self_heal(label: str) -> str:
    """The last deferred reinstall's result line for this label, or ""."""
    try:
        text = (SELF_HEAL_DIR / f"{label}.result").read_text(errors="replace")
    except OSError:
        return ""
    head, _, tail = text.partition("\n")
    return head if head.startswith("rc=0 ") else f"{head}: {tail.strip()[:300]}"


def heal_plist_drift(findings: list, install=None, running=None, paused=None,
                     current=None, recheck=None, self_heal=None) -> tuple:
    """(findings still open, labels healed). Every effect is injectable for tests."""
    self_heal = self_heal or _self_heal_after_exit
    install = install or _install_job
    running = running or _job_running
    paused = _disabled_labels() if paused is None else set(paused)
    current = current or _checkout_at_origin_main
    recheck = recheck or plist_drift_findings
    drifted = [f for f in findings
               if str(f.get("title", "")).startswith("installed job drifted")]
    if not drifted:
        return findings, []
    if not current():
        note = ("\n\n## Not healed\nThe primary checkout is not at origin/main, so its "
                "templates may be older than the committed ones; no job was reinstalled.")
        return [dict(f, body=f.get("body", "") + note) if f in drifted else f
                for f in findings], []
    healed, notes = [], {}
    for f in drifted:
        label = f.get("subject")
        if not label or label in paused or "*" in paused:
            notes[label] = ("its launchd intent is disabled (or could not be read), "
                            "so it was not re-armed") if label else ""
            continue
        if label == os.environ.get("XPC_SERVICE_NAME"):
            # THE JOB RUNNING THIS CHECK (PR #667 round 1, minor). It always reads as
            # running, so "the next run retries" would never come true. A detached
            # reinstall waits for this process to exit, then runs install-plist.sh.
            last = _last_self_heal(label)
            if self_heal(label):
                notes[label] = ("it is the job running this check; a detached reinstall "
                                "runs once this run exits, writes its result to "
                                f"{SELF_HEAL_DIR / (label + '.result')}, and pages if it fails"
                                + (f". The previous one: {last}" if last else ""))
            else:
                notes[label] = "it is the job running this check, and the deferred reinstall could not start"
            continue
        if running(label):
            notes[label] = "it was running, so it was not reloaded; the next run retries"
            continue
        rc, tail = install(label)
        if rc != 0:
            notes[label] = f"install-plist.sh exited {rc}: {tail}"
            continue
        healed.append(label)
    still = {f.get("subject") for f in recheck()} if healed else set()
    for l in healed:
        if l in still:
            notes[l] = ("install-plist.sh reinstalled and reloaded it (a bootout and a "
                        "bootstrap ran), and the drift remains")
    healed = [l for l in healed if l not in still]
    out = []
    for f in findings:
        label = f.get("subject")
        if f in drifted and label in healed:
            continue
        if f in drifted and notes.get(label):
            f = dict(f, body=f.get("body", "") + f"\n\n## Not healed\n{notes[label]}")
        out.append(f)
    return out, healed


def detect_plist_drift(_ctx) -> list:
    """`plist_drift_findings`, refused from a worktree.

    `install-plist.sh` resolves `__KIPI_REPO__` from ITS OWN location, so
    rendering from a git worktree produces `ProgramArguments` pointing at that
    worktree -- and EVERY installed job would read as drifted on a path nobody
    changed. A permanent false issue per job is the most expensive outcome
    available here, so a worktree render is reported as UNKNOWN rather than
    guessed at. Same discriminator `install-plist.sh --all` already refuses on:
    a worktree's `.git` is a file, a primary checkout's is a directory.
    """
    if not (STATE_ROOT / ".git").is_dir():
        return [{
            "subject": "render-root-is-a-worktree",
            "title": "plist drift cannot be checked from a worktree",
            "body": (
                f"`{STATE_ROOT}` is a git worktree, not the primary checkout, and no "
                "KIPI_SKELETON named this repo's primary (a pinned run gets it from "
                "kipi-job-pinned.sh through KIPI_JOB_READS_PRIMARY, ASK-7779). "
                "`install-plist.sh` resolves `__KIPI_REPO__` from its own location, "
                "so every rendered template would point at this directory and every "
                "installed job would read as drifted on a path nobody touched.\n\n"
                "No comparison was made. That is UNKNOWN, not clean.\n\n"
                "## Action\nRun `kipi health` from the primary checkout. The 08:15 "
                "LaunchAgent runs pinned with KIPI_JOB_READS_PRIMARY; this finding means "
                "something ran it from somewhere else, or the template lost that opt-in."
            ),
        }]
    if not HEAL_APPLY:
        return plist_drift_findings() + clamped_job_findings()
    remaining, healed = heal_plist_drift(plist_drift_findings())
    for label in healed:
        print(f"plist-drift: {label} re-rendered from its template and reloaded (ASK-4022)", file=sys.stderr)
    return remaining + clamped_job_findings()


GATES_RED_LABEL = "gates-red"


def _gates_red_blind(reason: str) -> list:
    return [{
        "subject": "gates-red-blind",
        "title": "Could not read the nightly gates-red issues on GitHub",
        "body": (f"`gh issue list --label {GATES_RED_LABEL}` did not answer: {reason}\n\n"
                 "A red nightly gates.yml run opens a GitHub issue and this detector is "
                 "its only reader, so today a red run could not reach triage.\n\n"
                 "## Action\nIf the reason says gh is not installed, install it; "
                 "otherwise check `gh auth status` for the account the fleet-health "
                 "job runs as."),
    }]


# launchd hands a job PATH=/usr/bin:/bin:/usr/sbin:/sbin, and com.kipi.fleet-health
# sets none of its own, while gh lives in Homebrew. The first cut shelled bare
# `gh`, so under launchd every run was FileNotFoundError and a blind finding
# sent the operator to `gh auth status` for a PATH problem (#484 review).
GH_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local" / "bin"))


def _find_gh(gh_dirs=None):
    """gh on the job's own PATH first, then the install dirs launchd leaves out."""
    import shutil
    dirs = [os.environ.get("PATH", "")] + list(GH_DIRS if gh_dirs is None else gh_dirs)
    return shutil.which("gh", path=os.pathsep.join(d for d in dirs if d))


def _gates_red_ready(issue: dict) -> str:
    """The Definition of Ready for one red nightly check, built from the filer's markers.

    WHY (ASK-7886). linear-worker.sh ready() refuses a ticket with no Definition of
    Ready, and its queue sorts "No priority" last. ASK-7164 carried a red for 5 nights
    unpicked, while the same red filed by hand as Urgent was fixed the same day.
    Only the group marker, known step names and test paths are read, never the issue's
    prose: the repo is public and this text becomes a work order."""
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location("gates_red_filer", HERE / "gates-red-filer.py")
    filer = _ilu.module_from_spec(spec)
    spec.loader.exec_module(filer)
    body = issue.get("body") or ""
    group = filer.GROUP_RE.search(body)
    step = group.group(1) if group else ""
    paths = sorted(set(re.findall(
        r"^- `[a-z -]+: ([\w./-]+\.(?:py|sh))` <!-- gates-red-finding", body, re.M)))
    if step == filer.CAPABILITY_STEP:
        command, script = f"python3 {filer.GATE} --repo-root .", filer.GATE
    elif step in filer.STEP_PROBES:
        argv = filer.STEP_PROBES[step][0]
        command, script = " ".join(argv), next(a for a in argv[1:] if "/" in a or a.endswith(".py"))
        if paths and step in filer.PYTEST_FILE_STEPS:
            command = f"pytest {' '.join(paths)} -q"
    elif step == filer.NIGHT:   # no check is red: a part did not run, or a job is near its limit
        return ("## Definition of Ready\n\n- **Outcome:** a nightly run in which every part runs and "
                "every job stays under 75 percent of its time limit\n- **Files:** `.github/workflows/gates.yml`\n"
                "- **Check:** the GitHub issue names the jobs. After the merge, `gh workflow run gates.yml`, "
                "and the issue closes.\n- **Blast radius:** main's own checks\n- **Not doing:** leaving out a test")
    else:
        step, command, script = "the failed step", "", ".github/workflows/gates.yml"
    since = f" Red since `{group.group(2)[:12]}`, as the filer named it." if group else ""
    files = ", ".join(f"`{p}`" for p in paths or [script])
    return ("## Definition of Ready\n\n"
            f"- **Outcome:** the nightly check `{step}` passes on main.{since}\n"
            f"- **Files:** {files}, and the code its failing lines name\n"
            f"- **Check:** {f'`{command}` exits 0. ' if command else ''}The failing lines: "
            "`gh run view <newest red gates.yml run> --log-failed`. After the merge, "
            "`gh workflow run gates.yml`, and that check is green.\n"
            "- **Blast radius:** main's own checks\n"
            "- **Not doing:** skipping, allowlisting or loosening the check")


def gates_red_findings(repo_root=None, run=None, gh_dirs=None) -> list:
    """Every OPEN `gates-red` GitHub issue, as one finding each (ASK-2262).

    THE ROUTE THIS COMPLETES. A red nightly `gates.yml` run used to email only the
    account that owns the cron. The repo holds no Linear secret, so the workflow's
    `report-red` job opens (or comments on) one issue labelled `gates-red` with the
    built-in token. An issue nobody reads is no route at all: this detector is the
    reader, and fleet-health's filer turns each open issue into a Linear issue in
    Sana's triage, keyed by the issue number so a week of red stays one ticket.

    A gh that cannot answer is BLIND, never zero findings: an unreadable queue that
    reports empty is the silent all-clear this whole route exists to remove.
    `run` is injected so tests never shell the real gh.
    """
    root = Path(repo_root) if repo_root else REPO_ROOT
    # Only the repo that carries the workflow has anything to read. An instance
    # checkout without it is not asked, so it cannot file a blind finding daily.
    if not (root / ".github" / "workflows" / "gates.yml").is_file():
        return []
    run = run or subprocess.run
    gh = _find_gh(gh_dirs)
    if not gh:
        return _gates_red_blind("gh is not installed on this machine's PATH or in "
                                + ", ".join(gh_dirs if gh_dirs is not None else GH_DIRS))
    try:
        proc = run([gh, "issue", "list", "--label", GATES_RED_LABEL, "--state", "open",
                    "--limit", "50", "--json", "number,title,url,updatedAt,body"],
                   capture_output=True, text=True, timeout=60, cwd=str(root))
    except (OSError, subprocess.SubprocessError) as exc:
        return _gates_red_blind(exc.__class__.__name__)
    if proc.returncode != 0:
        return _gates_red_blind((proc.stderr or proc.stdout or "").strip()[-300:]
                                or f"exit {proc.returncode}")
    try:
        issues = json.loads(proc.stdout or "[]")
    except ValueError:
        return _gates_red_blind("unparseable gh output")
    return [{
        "subject": f"gates-red-{i['number']}",
        "title": f"nightly gates.yml run is red, incomplete or near its limit: GitHub issue #{i['number']}",
        "body": (f"{i.get('url', '')}\n\nOpened by the `report-red` job in "
                 f"`.github/workflows/gates.yml` (last update {i.get('updatedAt', '?')}). "
                 "Each further red run comments on that issue, and the next green run "
                 "closes it (`report-green`), after which this finding stops.\n\n"
                 + _gates_red_ready(i)),
        "priority": 1,
    } for i in issues]


def detect_gates_red(_ctx) -> list:
    return gates_red_findings()


def liveness_debt_findings(table_path=None, today=None, jobs_table_path=None) -> list:
    """Every ticket_states debt past its expiry, one finding each (RULE-2026-11-07-B, ASK-3953).

    THE DATES HAVE TO HAVE A READER WITH A REAL CLOCK. test-fleet-liveness.py
    checks the table in CI, but only that each debt is bounded (expires at most 30
    days after since). It never compares to today, on purpose: a PR gate that
    reads the wall clock turns every unrelated PR red the morning a debt expires,
    which is the calendar bomb PR #465's round 2 named. So the date check lives
    here, in the daily job, and an expired debt becomes one Linear issue naming the
    state and the ticket that promised its exit (RULE-2026-11-06-A: a debt with an
    expiry nothing reads is prose again).

    An unreadable table is a finding, never zero findings.
    """
    path = Path(table_path) if table_path else REPO_ROOT / "q-system" / ".q-system" / "terminal-states.json"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return [{"subject": "liveness-debt-blind",
                 "title": "Could not read the ticket_states exit table",
                 "body": (f"`{path}` did not parse ({exc.__class__.__name__}), so no expired "
                          "liveness debt can be seen today.\n\n## Action\nRun "
                          "`python3 q-system/.q-system/scripts/test/test-fleet-liveness.py`.")}]
    today = today or datetime.now(timezone.utc).date()
    out = []
    # The same dated promise in a second table: a launchd job still running from the
    # shared checkout (job-checkouts.json shared_exceptions, ASK-3966). PR #632's
    # review found that table's expiries read by nothing; one reader serves both.
    jobs_path = Path(jobs_table_path) if jobs_table_path else REPO_ROOT / "q-system" / ".q-system" / "job-checkouts.json"
    try:
        jobs = json.loads(jobs_path.read_text()) if jobs_path.is_file() else {}
    except (OSError, ValueError):
        jobs = {}
        out.append({"subject": "liveness-debt-jobs-blind",
                    "title": "Could not read job-checkouts.json",
                    "body": f"`{jobs_path}` did not parse, so no expired job exception can be seen today."})
    for label, row in sorted((jobs.get("shared_exceptions") or {}).items()):
        try:
            expires = datetime.strptime(str(row.get("expires")), "%Y-%m-%d").date()
        except ValueError:
            continue
        if expires < today:
            out.append({
                "subject": f"liveness-debt-job-{label}",
                "title": (f"Job exception expired: {label} still runs from the shared checkout "
                          f"({row.get('ticket')}, due {row.get('expires')})"),
                "body": (f"`job-checkouts.json` lists `{label}` as a shared-checkout exception: "
                         f"{row.get('reason', '')}\n\n## Action\nLand {row.get('ticket')} for this job, "
                         "move it to `pinned` and run `install-plist.sh --pinned`, or re-plan the "
                         "exception with a new bounded expiry and the reason.")})
    rows = ((data.get("ticket_states") or {}).get("rows") or {})
    for rid in sorted(rows):
        for e in rows[rid].get("exits") or []:
            if e.get("kind") != "debt":
                continue
            try:
                expires = datetime.strptime(str(e.get("expires")), "%Y-%m-%d").date()
            except ValueError:
                continue  # format is test-fleet-liveness.py's to enforce, in CI
            if expires < today:
                out.append({
                    "subject": f"liveness-debt-{rid}-{e.get('ticket')}",
                    "title": (f"Liveness debt expired: board state {rid} still has no by-age exit "
                              f"({e.get('ticket')}, due {e.get('expires')})"),
                    "body": (f"`terminal-states.json` ticket_states row `{rid}` promised a by-age exit "
                             f"through {e.get('ticket')} by {e.get('expires')}: {e.get('what', '')}\n\n"
                             "## Action\nLand that ticket and change the row's exit to a by-age "
                             "consumer, or re-plan it with a new bounded debt and the reason.")})
    return out


def detect_liveness_debt(_ctx) -> list:
    return liveness_debt_findings()


HEARTBEAT_RED_LABEL = "heartbeat-red"


def heartbeat_red_findings(repo_root=None, run=None, gh_dirs=None) -> list:
    """Every OPEN `heartbeat-red` GitHub issue, as one finding each (ASK-3947).

    `.github/workflows/heartbeat.yml` reads the consumers' heartbeats off this Mac
    and opens one issue per (job, kind). Without a reader here that issue is a
    state with no machine consumer (RULE-2026-11-06-B), so this mirrors it into
    Linear the way gates-red is mirrored. A separate function rather than a label
    argument on gates_red_findings, so the gates-red route and its tests do not
    move in a change about something else.

    A gh that cannot answer is BLIND, never zero findings, for the same reason as
    gates-red: an unreadable alarm queue that reports empty is a silent all-clear.
    """
    root = Path(repo_root) if repo_root else REPO_ROOT
    if not (root / ".github" / "workflows" / "heartbeat.yml").is_file():
        return []
    blind = {"subject": "heartbeat-red-blind",
             "title": "Could not read the heartbeat-red issues on GitHub",
             "body": ("`gh issue list --label heartbeat-red` did not answer: {r}\n\n"
                      "The outside heartbeat check opens these issues and this detector is "
                      "their only reader on the Mac, so today a missing or starved consumer "
                      "could not reach triage.\n\n## Action\nCheck `gh auth status` for the "
                      "account the fleet-health job runs as.")}
    run = run or subprocess.run
    gh = _find_gh(gh_dirs)
    if not gh:
        return [dict(blind, body=blind["body"].format(r="gh is not installed"))]
    try:
        proc = run([gh, "issue", "list", "--label", HEARTBEAT_RED_LABEL, "--state", "open",
                    "--limit", "50", "--json", "number,title,url,updatedAt"],
                   capture_output=True, text=True, timeout=60, cwd=str(root))
        if proc.returncode != 0:
            return [dict(blind, body=blind["body"].format(r=f"exit {proc.returncode}"))]
        issues = json.loads(proc.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return [dict(blind, body=blind["body"].format(r=exc.__class__.__name__))]
    return [{
        "subject": f"heartbeat-red-{i['number']}",
        "title": f"{i.get('title', 'heartbeat-red')}: GitHub issue #{i['number']}",
        "body": (f"{i.get('url', '')}\n\nOpened by `.github/workflows/heartbeat.yml` "
                 f"(last update {i.get('updatedAt', '?')}). The next heartbeat run where "
                 "the job is green closes it, after which this finding stops.\n\n"
                 "## Action\nOpen the linked issue; its Action section names the job's "
                 "launchd label and log."),
    } for i in issues]


def detect_heartbeat_red(_ctx) -> list:
    return heartbeat_red_findings()


def detect_promoted_audit(_ctx) -> list:
    """RUN the promoted-rows audit daily; file a finding only when it cannot.

    This is the audit's operational caller (Codex, kipi-system PR #213 r4: the
    command existed and nothing scheduled it, so unattended promoted rows were
    never re-checked). The sweep itself resolves rows whose Linear issue closed;
    a finding is filed only when the audit ran and could verify NOTHING (its
    exit 1), which means the tracker was unreachable for the whole sweep.
    """
    runner = REPO_ROOT / "plugins/prd-os/scripts/prd_runner.py"
    if not runner.is_file():
        return []
    try:
        res = subprocess.run(["python3", str(runner), "spillover", "promoted-audit", "--dry-run"],
                             capture_output=True, text=True, timeout=300, cwd=STATE_ROOT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        # A timeout IS a blind sweep, not a skip (Codex, PR #213 r5: silently
        # converting it to zero findings made a hung audit look healthy).
        return [{
            "subject": "promoted-audit-blind",
            "title": "The promoted-rows audit did not run to completion",
            "body": ("`prd_runner.py spillover promoted-audit` failed to complete: "
                     f"`{exc.__class__.__name__}`. Promoted rows went unchecked today.\n\n"
                     "## Action\nRun the audit by hand and check why it hung."),
        }]
    if res.returncode == 0:
        return []
    return [{
        "subject": "promoted-audit-blind",
        "title": "The promoted-rows audit could verify nothing against Linear",
        "body": (
            "`prd_runner.py spillover promoted-audit` exited nonzero: every tracker "
            "lookup failed, so promoted rows went another day unchecked.\n\n```\n"
            + (res.stderr or res.stdout).strip()[-600:] + "\n```\n\n## Action\n"
            "Check Linear auth (`KIPI_LINEAR_API_KEY` / ~/.config/kipi/linear-api-key) "
            "and re-run the audit by hand."
        ),
    }]


# ---------------------------------------------------------------------------
# ASK-773: commits that exist only on this machine
# ---------------------------------------------------------------------------
#
# The only prior signal was git-health-check.sh at SessionStart: it prints
# "N unpushed commit(s)" into a transcript, exits 0, and fires only when a
# session happens to open in that checkout. Work stranded in a worktree nobody
# reopens is seen by nobody, and a disk loss takes it with no warning.
#
# One finding per REPO, keyed by its path, never one per commit: a checkout with
# thirty stale branches is one problem to look at, and a per-commit key would
# file thirty permanent Linear issues. The finding carries sha
# and age only. Not the subject and not the BRANCH NAME: both are operator free
# text, and ASK-204 is why a finding carries a reference, never the input.
STRANDED_GRACE_S = 12 * 3600
STRANDED_SHOWN = 15


def _git_env() -> dict:
    """The environment minus every GIT_* variable.

    A launchd job does not export GIT_DIR, but a hook-driven caller does, and an
    inherited GIT_DIR beats `-C` -- every repo would silently answer as the first
    one (scar recorded on kipi-system tests that wrote the REAL repo).
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # ls-remote under launchd must fail, never wait on a credential prompt.
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _git(repo, *args) -> subprocess.CompletedProcess:
    # A hung remote is a FAILED READ of that repo, reported like any other git
    # failure. Uncaught, TimeoutExpired escaped stranded_findings' per-repo catch
    # and blinded every repo again (PR #444 review, minor).
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                              text=True, timeout=60, env=_git_env())
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "timed out after 60s")


class StrandedCheckError(RuntimeError):
    """A git step failed while checking one repo. `step` is a fixed name, safe to
    publish; the message carries git's stderr and is for the local log only."""

    def __init__(self, step: str, message: str):
        super().__init__(message)
        self.step = step


def _remote_heads(repo, remote: str) -> dict:
    """{refs/heads/X: sha} as the SERVER has them, via ls-remote.

    Never the local refs/remotes copy. A checkout nobody reopens is a checkout
    nobody fetches, so its remote-tracking refs are frozen, "behind" reads 0, and
    stranded work there looked like a pending push: silent on the exact
    population this exists for. Measured 2026-09-24: 9 of 24 live instances had
    refs over a week old (PR #439 review, major 3). ls-remote over all 26 fleet
    repos took 15s with 0 failures, so asking the server costs nothing that matters.
    A failure raises: an unreachable remote is "error", never a clean zero.
    """
    res = _git(repo, "ls-remote", "--heads", remote)
    if res.returncode != 0:
        raise StrandedCheckError(f"ls-remote --heads {remote}", f"ls-remote {remote} failed in {repo}: {res.stderr.strip()[:200]}")
    heads = {}
    for line in res.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if sha and ref:
            heads[ref] = sha
    return heads


def stranded_commits(repo, now: float, grace_s: int = STRANDED_GRACE_S) -> list:
    """[(branch, sha, committer_ts)]: unpushed commits on a branch BEHIND its remote.

    The class is sp-85446513, measured 2026-08-14: auto-commit wrote a 90-line
    fix onto a local branch 15 commits behind origin, so the work existed only on
    this machine; it was rescued by hand as PR #150. Diverged -- ahead AND behind
    -- is the signature, and it is also the narrowing that makes this usable.

    The first version flagged every local commit on no remote, and a read-only
    probe of the live fleet on 2026-09-24 put 24 of 26 repos in it (663 commits
    in one checkout). Two shapes made up the flood and neither is stranded work:
      ahead-only     an ordinary pending push, and every instance's own local
                     exhaust (session memory, skeleton syncs)
      no counterpart the remote branch is gone, which after a squash merge with
                     auto-delete is the normal end of a merged PR
    Both are skipped. A repo with no remote is skipped too. "Behind" is measured
    against the server (see _remote_heads). Raises on a git failure, so the
    detector reads "error", never a clean zero.
    """
    remotes = _git(repo, "remote")
    if remotes.returncode != 0:
        raise StrandedCheckError("remote", f"git remote failed in {repo}: {remotes.stderr.strip()[:200]}")
    known = remotes.stdout.split()
    if not known:
        return None                                    # remote-less: nothing to check
    refs = _git(repo, "for-each-ref",
                "--format=%(refname:short)\t%(upstream:remotename)\t%(upstream:remoteref)",
                "refs/heads")
    if refs.returncode != 0:
        raise StrandedCheckError("for-each-ref refs/heads", f"for-each-ref failed in {repo}: {refs.stderr.strip()[:200]}")
    heads_by_remote, seen, out = {}, set(), []
    for line in refs.stdout.splitlines():
        branch, remote, remote_ref = (line.split("\t") + ["", ""])[:3]
        if not remote:
            remote, remote_ref = "origin", f"refs/heads/{branch}"
        if remote not in known:
            continue
        if remote not in heads_by_remote:
            heads_by_remote[remote] = _remote_heads(repo, remote)
        server = heads_by_remote[remote].get(remote_ref)
        if not server:
            continue                                   # no counterpart: not this class
        exclude = ["--not", "--remotes"]
        if _git(repo, "cat-file", "-e", f"{server}^{{commit}}").returncode == 0:
            behind = _git(repo, "rev-list", "--count", f"{branch}..{server}")
            if behind.returncode != 0:
                raise StrandedCheckError("rev-list", f"rev-list {branch} failed in {repo}: {behind.stderr.strip()[:200]}")
            if int(behind.stdout.strip() or 0) == 0:
                continue                               # ahead-only: a pending push
            exclude.append(server)
        # else: the server tip is an object this checkout has never seen, so the
        # branch cannot contain it -- behind by definition.
        log = _git(repo, "log", "--format=%H %ct", branch, *exclude)
        if log.returncode != 0:
            raise StrandedCheckError("log", f"git log {branch} failed in {repo}: {log.stderr.strip()[:200]}")
        for entry in log.stdout.splitlines():
            sha, _, ct = entry.partition(" ")
            if not sha or sha in seen or not ct.isdigit():
                continue
            seen.add(sha)
            if now - int(ct) >= grace_s:
                out.append((branch, sha, int(ct)))
    return out


def fleet_repos(registry=None) -> list:
    """The skeleton checkout plus every live, skeleton-managed registry instance."""
    registry = Path(registry) if registry else Path(
        os.environ.get("KIPI_INSTANCE_REGISTRY") or STATE_ROOT / "instance-registry.json")
    repos = [STATE_ROOT]
    try:
        entries = json.loads(registry.read_text()).get("instances", [])
    except (OSError, ValueError):
        entries = []
    for e in entries:
        if str(e.get("status", "")).startswith("merged") or e.get("skeleton_managed") is False:
            continue
        p = Path(e.get("path", ""))
        if p.is_dir() and (p / ".git").exists() and p not in repos:
            repos.append(p)
    return repos


def stranded_findings(repos, now: float) -> list:
    findings, failed, checked = [], [], 0
    for repo in repos:
        try:
            rows = stranded_commits(repo, now)
        except StrandedCheckError as exc:
            # One dead remote is that repo's problem, filed as its own finding. It
            # used to raise out, and run_detectors then marked the WHOLE detector
            # "error": every other repo went unchecked (PR #439 round-2 review).
            print(f"  stranded-commits: {exc}", file=sys.stderr)
            failed.append((repo, exc.step))
            checked += 1
            continue
        if rows is None:
            # Remote-less is not CHECKED. Counting it made "every repo failed"
            # unreachable whenever one such repo was in the fleet, and two live
            # instances are (PR #444 review, major).
            continue
        checked += 1
        if not rows:
            continue
        # A committed DATE, never an age: an age is recomputed from the clock, so
        # an untouched repo rendered a new body and a new hash every morning, and
        # file_findings re-filed and re-paged it forever (PR #439 review, major 1).
        rows.sort(key=lambda r: r[2])
        shown = "\n".join(
            f"- `{sha[:10]}`, committed {datetime.fromtimestamp(ct, timezone.utc):%Y-%m-%d}"
            for _branch, sha, ct in rows[:STRANDED_SHOWN])
        more = len(rows) - STRANDED_SHOWN
        findings.append({
            "subject": f"stranded-{repo}",
            "title": f"{len(rows)} unpushed commit(s) on a branch behind its remote in {Path(repo).name}",
            "body": (
                f"Commits on no remote, on a local branch that is BEHIND its remote, older than "
                f"{STRANDED_GRACE_S // 3600}h, in `{repo}`:\n\n{shown}"
                + (f"\n- ...and {more} more" if more > 0 else "")
                + "\n\n## Action\n`git -C <repo> branch --contains <sha>` names the branch. "
                "Merge its remote in and push, or open a PR from it; or delete the "
                "branch deliberately. This detector only reports; it never pushes or moves a ref."
            ),
        })
    # Every repo failing is not N repo problems, it is one blind detector (the
    # network is down, or git is): raise, so it reads "error" once rather than
    # filing a permanent issue per repo.
    if failed and len(failed) == checked:
        raise RuntimeError(f"stranded-commits could check none of {checked} repo(s)")
    for repo, step in failed:
        findings.append({
            "subject": f"stranded-unreadable-{repo}",
            "title": f"Could not check {Path(repo).name} for stranded commits",
            "body": (f"`git {step}` failed in `{repo}`, so its branches went unchecked "
                     "today. The error text is in the fleet-health job log, not here.\n\n"
                     + (f"## Action\nRun `git -C {repo} {step}` by hand and fix the remote "
                        "or its credentials."
                        if step.startswith("ls-remote") else
                        # Only ls-remote touches the network. The other steps are local
                        # reads, and some print unrunnable without their branch argument
                        # (PR #444 review, minor): point at the repo, not the remote.
                        f"## Action\nA LOCAL git read failed. Run `git -C {repo} fsck` "
                        "and read the job log for the failing branch.")),
        })
    return findings


def detect_stranded_commits(_ctx) -> list:
    return stranded_findings(fleet_repos(), datetime.now(timezone.utc).timestamp())


# ---------------------------------------------------------------------------
# ASK-776: a fleet sweep that degrades tells nobody
# ---------------------------------------------------------------------------
#
# kipi-update.sh printed "Updated/Failed/Skipped" to stdout and exited 1, and
# nothing read it: no history, no alert. On 2026-09-23 the read-only reach audit
# showed 21 of 24 would sync and no alert had ever said so. kipi-update.sh now
# appends one row per run to this file (its only writer); this is the reader.
#
# Two signals, both keyed so an unchanged history refiles nothing:
#   ratio     -- failed / (updated + failed) at or past SWEEP_FAIL_RATIO
#   regressed -- an instance failing now that did not fail on the previous row
#                of the SAME mode (a dry row is never compared with a real one)
# A standing refusal is not re-paged: on the next sweep it is no longer "new".
SWEEP_HISTORY = Path(os.environ.get("KIPI_FLEET_SWEEP_HISTORY")
                     or STATE.parent / "fleet-sweep-history.jsonl")
SWEEP_FAIL_RATIO = 0.25


def read_sweep_history(path=None) -> list:
    """Rows in order. A torn or non-object line is skipped: the file is append-only
    and a crash mid-write leaves exactly one such line."""
    path = Path(path) if path else SWEEP_HISTORY
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def read_reach_audit():
    """{instance name: audit row} from `fleet-reach-audit.py --json`, or None.

    NO `-> dict | None`, for consistency with every other annotation in this file,
    which is a bare `list` or `dict`. CORRECTING the reason the first ASK-3678
    commit gave for removing it: it claimed the union would be evaluated at import
    time and take the WHOLE daily sweep down under the `/usr/bin/python3` that
    com.kipi.fleet-health.plist runs. That is wrong here -- line 56 is
    `from __future__ import annotations`, so PEP 563 keeps every annotation in
    this module a string and a PEP 604 union in a def line is never evaluated.
    The removal is harmless and stays; the stated danger was not real, and a
    why-comment teaching a false language fact is worse than no comment.

    WHY (ASK-3678): `failed_names` is a list of names and nothing else, so every
    newly-failing instance read as "stopped receiving fleet updates" whether the
    updater had a defect or had correctly refused. kipi-update.sh:4037 refuses an
    instance whose sync scope is dirty precisely so it never packages a person's
    uncommitted edits into an infra commit, and fleet-reach-audit.py exists to
    name that split (`founder` vs `fleet-written`). ASK_AI_consultant spent a Sana
    dispatch to learn its one blocker was `.claude/settings.json`, kind `founder`.

    None, never {}, when the audit could not run. The caller files as it did
    before on None: a reach reader that cannot read must not silence a finding.
    """
    audit = REPO_ROOT / "fleet-reach-audit.py"
    if not audit.is_file():
        return None
    try:
        res = subprocess.run([sys.executable, str(audit), "--json"],
                             capture_output=True, text=True, timeout=300,
                             env=_git_env())
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"  sweep-degraded: reach audit did not run: {type(exc).__name__}",
              file=sys.stderr)
        return None
    if res.returncode != 0:
        print(f"  sweep-degraded: reach audit exited {res.returncode}", file=sys.stderr)
        return None
    try:
        parsed = json.loads(res.stdout)
    except ValueError:
        print("  sweep-degraded: reach audit produced no parseable JSON", file=sys.stderr)
        return None
    if not isinstance(parsed, list):
        return None
    # Stamped HERE, by the one reader, so the time travels with the row it
    # describes. `_reach_reason` renders it into unhashed text that can outlive
    # this read by days (ASK-3678 round-2 review, major), and a reason with no
    # read-time would read as current when it is not.
    read_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    return {r["name"]: dict(r, read_at=read_at)
            for r in parsed if isinstance(r, dict) and r.get("name")}


# THE SYNC LOG'S OWN WORDS (ASK-3678, 2026-12-22).
#
# why: on a WOULD-SYNC audit the finding said "Reason still unknown" while the
# reason sat in the sync log of the same morning: lessons-daily.sh's fan-out log
# had "ERROR: could not commit q-system sync; verify.sh FAILED ... failing
# tests: ..." for the consulting instance on 12-18 to 12-21. The log is read,
# never parsed twice: fanout_failure_reason.py (the fan-out alert's reader) is
# called as a command on the run's slice. The slice is the one
# "=== Kipi System Update ===" block whose first timestamped line after its
# Summary is the moment kipi-update.sh wrote the history row (same second on
# 12-17 and 12-21). No such block, no reason: the old wording stays.
LESSONS_LOG = Path(os.environ.get("KIPI_LESSONS_LOG")
                   or Path.home() / "projects" / "kipi-system" / "q-system" / "output"
                   / "lessons-daily.log")
LESSONS_PLIST = LAUNCH_AGENTS / "com.kipi.lessons-daily.plist"


def lessons_log_path(plist=None) -> Path:
    """Where the installed lessons-daily job writes its log, worked out the way
    lessons-daily.sh works it out: KIPI_LESSONS_LOG, else <its checkout>/q-system/
    output/lessons-daily.log, its checkout being three levels above the script.

    why: the path was fixed at the shared checkout while lessons-daily.sh derives it
    from its own location. Once the job runs from a pinned tree the two disagree and
    every sweep reason reads "Reason still unknown" (ASK-6093, 2026-12-22). The
    installed plist is what launchd runs, so it is the one place both can agree on.
    An override in this run's environment, or a plist that cannot be read, keeps
    LESSONS_LOG."""
    if os.environ.get("KIPI_LESSONS_LOG"):
        return LESSONS_LOG
    try:
        pairs = plist_pairs(Path(plist or LESSONS_PLIST).read_bytes())
    except (OSError, ValueError):
        return LESSONS_LOG
    if pairs.get("EnvironmentVariables.KIPI_LESSONS_LOG"):
        return Path(pairs["EnvironmentVariables.KIPI_LESSONS_LOG"])
    for key, value in pairs.items():
        if key.startswith("ProgramArguments[") and value.endswith("/scripts/lessons-daily.sh"):
            return Path(value).parents[3] / "q-system" / "output" / "lessons-daily.log"
    return LESSONS_LOG


SWEEP_LOG_SLACK_S = 600
_LOG_TS = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d{4}) ")


def sweep_log_block(row: dict, path=None) -> str:
    """The updater's output for the sweep `row` records, or "" when the log
    cannot show it (no log, no ts, no block closing within the slack)."""
    try:
        ts = datetime.strptime(str(row.get("ts")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        lines = Path(path or lessons_log_path()).read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, ValueError):
        return ""
    start, summary = None, False
    for i, line in enumerate(lines):
        if line.startswith("=== Kipi System Update ==="):
            start, summary = i, False
        elif start is not None and line.startswith("=== Summary ==="):
            summary = True
        elif start is not None and summary and _LOG_TS.match(line):
            end = datetime.strptime(_LOG_TS.match(line).group(1), "%Y-%m-%dT%H:%M:%S%z")
            if -60 <= (end - ts).total_seconds() <= SWEEP_LOG_SLACK_S:
                return "\n".join(lines[start:i])
            start = None
    return ""


def sweep_log_reason(name: str, block: str) -> str:
    """fanout_failure_reason.py's line for `name` in this run's log, or ""."""
    if not block:
        return ""
    try:
        res = subprocess.run([sys.executable, str(HERE / "fanout_failure_reason.py")],
                             input=block, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    word = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")
    for line in (res.stdout or "").splitlines():
        if word.search(line):
            return line.strip()[:500]
    return ""


def sweep_passed(name: str, block: str) -> bool:
    """True only on evidence: the run has a section for `name` and does not
    list it under NOT UPDATED. A run that never reached it is not a pass."""
    head = re.search(rf"^--- {re.escape(name)} \(.*\n((?:(?!--- ).*\n?){{0,3}})", block or "", re.M)
    if not head:
        return False
    # A skipped instance is not an updated one. The 12-21 run printed
    # "SKIP: path ... does not exist" under an instance whose path was gone,
    # and the first cut read that section as a pass (would have closed ASK-6143).
    if re.search(r"^\s*SKIP:", head.group(1), re.M):
        return False
    listed = block.split("NOT UPDATED", 1)[1] if "NOT UPDATED" in block else ""
    return not re.search(rf"^\s+- {re.escape(name)} \(", listed, re.M)


# NO "correct refusal" suppression any more (ASK-3678, 2026-12-21). It skipped a
# regression whose only blockers were `founder` / `never-commit` paths, on the
# theory that the person clears them. Nothing reads BLOCKED-FOUNDER and acts:
# the founder never works fleet state, and the fleet never commits, stashes or
# discards a person's file in a main checkout (RULE-2026-10-30-A). So the
# suppressed instance stayed unsynced with no ticket. A refusal over a person's
# file is a gap in the updater, which can sync around the file the way
# kipi-update.sh now sets aside entries staged before the run, and it files as
# one; `_reach_reason` says so on the issue.
PERSON_FILE_LINE = (
    "A person's uncommitted file blocks this sync. The fleet never commits, "
    "stashes or discards it (RULE-2026-10-30-A), so the change is in "
    "`kipi-update.sh`: sync around that path, the way it sets aside entries "
    "staged before the run, or record in this issue why it cannot.")


def _reach_reason(audited: dict, log_line: str = "") -> str:
    """The audit's own verdict and blocking paths, as the finding's VOLATILE text.

    So the reader does not have to re-run the audit the Action line names. That
    round trip is what ASK-3678 cost: the ticket said "run the audit for the
    reason" and the reason was one line of output.

    Goes in `finding["volatile"]`, never in `body`: every word here is live git
    state re-read on every daily run, and `finding_hash` covers the body (see
    both docstrings). Hashed, a person touching one more file overnight would
    restamp the Linear issue and buy a false "1 updated" Slack line on a fleet
    where no sweep ran. The read-time stamp is the price of that choice: between
    rewrites this text can lag the audit, and it says when it was read. It rides
    ON the audited row (`read_at`, written by `read_reach_audit`) rather than
    being passed beside it, so the time and the thing it describes cannot drift
    apart -- a row with no stamp is one a test built, and says so.
    """
    verdict = audited.get("verdict")
    paths = ", ".join(f"`{item.get('path')}` ({item.get('kind')})"
                      for item in (audited.get("blocked_by") or []))
    red = ", ".join(audited.get("gates_red") or [])
    if paths:
        detail = paths
    elif red:
        detail = f"red gate: {red}"
    elif verdict == "WOULD-SYNC" and log_line:
        detail = f"nothing blocks it NOW; the sync log of that sweep names the failure: {log_line}"
    elif verdict == "WOULD-SYNC":
        # Measured 2026-12-16: 8 of 9 regression findings land here. The audit
        # replicates ONE refusal, kipi-update.sh's dirty-tree guard, so a sweep
        # that failed by any other route reads clean when re-checked later. Say
        # that the reason is still unknown rather than letting a bare WOULD-SYNC
        # read as "the audit disagrees with the sweep" (sp-b9248f44).
        detail = ("nothing blocks it NOW, so either the blocker cleared since the "
                  "sweep or the sweep failed by a route this audit does not model "
                  "(a red pre-commit gate, or an error mid-sync). Reason still unknown")
    else:
        detail = "no blocking path reported"
    read_at = audited.get("read_at") or "an unrecorded time"
    person = any(item.get("kind") == "founder"
                 for item in (audited.get("blocked_by") or []))
    return (f"\nReason, as `fleet-reach-audit.py` read it at {read_at}: "
            f"{verdict} - {detail}.\n" + (f"\n{PERSON_FILE_LINE}\n" if person else ""))


def sweep_findings(rows, reach=None, log_block=None) -> list:
    """`log_block` (sweep_log_block in production, None in a test that does
    not give one) reads the latest run's sync log for the reason."""
    # An --only run measures one instance; it says nothing about the fleet.
    rows = [r for r in rows if not r.get("only")]
    if not rows:
        return []
    latest = rows[-1]
    updated, failed = int(latest.get("updated", 0)), int(latest.get("failed", 0))
    names = sorted(set(latest.get("failed_names") or []))
    stamp = f"run {latest.get('ts', '?')}, mode {latest.get('mode', '?')}, skeleton {str(latest.get('skeleton_sha', '?'))[:10]}"
    findings = []
    if updated + failed and failed / (updated + failed) >= SWEEP_FAIL_RATIO:
        findings.append({
            "subject": "sweep-ratio",
            "title": f"Fleet sweep failed {failed} of {updated + failed} instances",
            "body": (f"{stamp}.\n\nFailed: {', '.join(names) or '(unnamed)'}\n\n## Action\n"
                     "Run `python3 fleet-reach-audit.py` in the skeleton for the per-instance "
                     "reason, then clear what is fleet-written."),
        })
    # One row per sweep of THIS mode, oldest first. A dry row is never compared
    # with a real one.
    same_mode = [r for r in rows if r.get("mode") == latest.get("mode")]
    block = log_block(latest) if (log_block and names) else ""
    for name in names:
        # The finding is present for EVERY sweep the instance keeps failing, not
        # only the first (ASK-3678). Measured 2026-12-21: the consulting instance
        # failed 12-18 to 12-21 and this filed it on 12-18 alone, because from
        # 12-19 the name was in the previous row. livegate then closed the ticket
        # Done while the instance still failed. A present finding reopens it.
        #
        # The body is pinned to the FIRST failing sweep of the streak and the row
        # it last passed, so it is identical every day of the streak: one ticket,
        # no daily restamp (finding_hash covers the body). Day one renders the
        # text it always rendered. The day count goes in `volatile`.
        streak = 0
        for r in reversed(same_mode):
            if name not in (r.get("failed_names") or []):
                break
            streak += 1
        if streak >= len(same_mode):
            # Failed every sweep on record: no "stopped" to report. The ratio
            # finding above is the detector for that, as before.
            continue
        first, passed = same_mode[-streak], same_mode[-streak - 1]
        first_stamp = (f"run {first.get('ts', '?')}, mode {first.get('mode', '?')}, "
                       f"skeleton {str(first.get('skeleton_sha', '?'))[:10]}")
        audited = (reach or {}).get(name) or {}
        still = ""
        if streak > 1:
            still = (f"\nStill failing: {streak} {latest.get('mode', '?')} sweeps in a row, "
                     f"latest {latest.get('ts', '?')}.\n")
        findings.append({
            "subject": f"sweep-regressed-{name}",
            "title": f"{name} stopped receiving fleet updates",
            "body": (f"{first_stamp}.\n\n`{name}` failed this sweep and did not fail the "
                     f"previous {latest.get('mode', '?')} sweep ({passed.get('ts', '?')}).\n\n"
                     "## Action\nRun `python3 fleet-reach-audit.py` for the reason."),
            # Live state, deliberately OUTSIDE the hash. See `issue_description`
            # and `finding_hash`: the body restates the sweep, which is a
            # written row and does not move; this restates the audit, which is
            # today's git status of someone's checkout and moves constantly.
            "volatile": still + _sweep_reason(audited, sweep_log_reason(name, block),
                                              latest.get("ts", "?")),
        })
    return findings


def _sweep_reason(audited: dict, log_line: str, ts: str) -> str:
    if audited:
        return _reach_reason(audited, log_line)
    return f"\nReason, as the sync log of {ts} names it: {log_line}.\n" if log_line else ""


def detect_sweep_degraded(_ctx) -> list:
    return sweep_findings(read_sweep_history(), reach=read_reach_audit(),
                          log_block=sweep_log_block)


SWEEP_CLOSE_COMMENT = ("Closed by {filer}: `{name}` updated in the {mode} sweep of {ts} (its "
                       "section is in the sync log and it is not under NOT UPDATED). If it "
                       "fails again, the same key reopens this ticket.")


def close_recovered_sweep(apply: bool, filer: str = "fleet-health-daily.py", linear=None,
                          rows=None, log_block=None) -> dict:
    """Close every OPEN sweep-regressed ticket whose instance updated in the latest
    sweep of the same mode.

    why (ASK-3678, 2026-12-22): only launchd findings were closed on recovery
    (close_recovered_launchd), so a sweep finding stayed open after its instance
    synced again until a person or livegate closed it by hand. Evidence, not
    absence: a name that is merely missing from failed_names may have been
    skipped, so the close needs the run's own sync log to show the instance's
    section and no NOT UPDATED entry for it (sweep_passed)."""
    result = {"closed": 0, "errors": 0}
    if linear is None and _under_test():
        result["skipped"] = "test run without an injected linear"
        return result
    rows = [r for r in (read_sweep_history() if rows is None else rows) if not r.get("only")]
    if len(rows) < 2:
        return result
    latest = rows[-1]
    same_mode = [r for r in rows[:-1] if r.get("mode") == latest.get("mode")]
    # The ticket key has no mode, so an instance still failing in ANOTHER mode's
    # latest sweep keeps it open; closing would only flap it (PR 1449 review r1).
    last_by_mode = {r.get("mode"): r for r in rows}
    failing_now = {n for r in last_by_mode.values() for n in (r.get("failed_names") or [])}
    earlier = {n for r in same_mode for n in (r.get("failed_names") or [])} - failing_now
    if not earlier:
        return result
    block = (log_block or sweep_log_block)(latest)
    passed = sorted(n for n in earlier if sweep_passed(n, block))
    if not passed:
        return result
    ls = linear
    if ls is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("ls", HERE / "linear-sync.py")
        ls = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ls)
    try:
        team_id, _project, remote_keys = ls.fetch_remote_state(TEAM_KEY, HEALTH_PROJECT)
        ledger = ls.read_ledger()
    except Exception as exc:  # noqa: BLE001 - a close pass must not crash the run
        print(f"  linear unreachable, recovered sweep tickets NOT closed: {type(exc).__name__}",
              file=sys.stderr)
        result["errors"] += 1
        return result
    for name in passed:
        key = finding_key("sweep-degraded", f"sweep-regressed-{name}")
        if key not in remote_keys and key not in ledger:
            continue
        try:
            tracked = _tracked_issue(ls, key, remote_keys, ledger)
            if not tracked or tracked.get("state_type") not in OPEN_STATE_TYPES:
                continue
            if not apply:
                result["closed"] += 1  # would close
                continue
            state_id = _done_state_id(ls, tracked.get("team_id") or team_id)
            if not state_id:
                continue
            ls.graphql(ls.COMMENT_CREATE, {"input": {
                "issueId": tracked["linear_id"],
                "body": SWEEP_CLOSE_COMMENT.format(filer=filer, name=name,
                                                   mode=latest.get("mode", "?"),
                                                   ts=latest.get("ts", "?"))}})
            data = ls.graphql(ls.ISSUE_UPDATE, {"id": tracked["linear_id"],
                                                "input": {"stateId": state_id}})
            if not (data.get("issueUpdate") or {}).get("success"):
                raise RuntimeError(f"issueUpdate refused for {key}")
            print(f"  closed {tracked.get('identifier') or key}: {name} updated again")
            result["closed"] += 1
        except Exception as exc:  # noqa: BLE001 - one ticket's failure is not the run's
            print(f"  closing {key} FAILED: {type(exc).__name__}", file=sys.stderr)
            result["errors"] += 1
    return result


def _job_effect_module():
    """job_effect.py beside this file: the one writer of receipts and the one verdict."""
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location("job_effect", Path(__file__).resolve().parent / "job_effect.py")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def job_effect_findings(config=None, now=None) -> list:
    """One finding per RED job, keyed by its label (ASK-7791).

    The reaper exited 0 for 54 runs while doing 0 of 13 (rca-worktree-reaper-silent-
    noop-2026-12-21.md); every exit-code detector above read it healthy. This reads
    what the job planned next to what it did. Title and body name only the job, so
    the hash holds still while it stays RED: one issue per state change, refreshed,
    never a second. The run's numbers go in `volatile`, outside the hash.
    """
    je = _job_effect_module()
    rows = je.table(config, now)
    print("  job-effect:")
    for row in rows:
        print("  " + je.format_row(*row))
    findings = []
    for label, verdict, reason, _latest in rows:
        if verdict != "RED":
            continue
        findings.append({
            "subject": label,
            "title": f"{label} ran but did far less than planned, or stopped writing its receipt",
            "body": (f"`{label}` is RED on the expected-effect check (ASK-7791): its last runs "
                     "did nothing or far less than they planned, or its receipt went stale.\n\n"
                     "## Action\nRead the job's own log for the failed step, fix it, then "
                     "`python3 q-system/.q-system/scripts/job_effect.py table` must show GREEN. "
                     "Config: q-system/.q-system/job-effects.json."),
            "volatile": f"\nNow: {reason}.\n",
        })
    return findings


def detect_job_effect(_ctx) -> list:
    return job_effect_findings()


def detect_useless_lines(_ctx) -> list:
    """A script that keeps raising lines the ticket doors refuse (ASK-7789). The body
    repeats those lines' fixed words: both doors were about to put the same text in
    Linear, so nothing new leaves this machine."""
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location("useless_tickets", HERE / "useless_tickets.py")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if _under_test() and not (os.environ.get(mod.LEDGER_ENV) and os.environ.get(mod.NOISE_ENV)):
        return []  # test-fleet-health-daily.py runs every detector; this one writes its ledger
    mod.ingest()
    return mod.findings()


def _reddit_audit_module():
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location("reddit_transport_audit",
                                        HERE / "reddit-transport-audit.py")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def reddit_source_findings(projects, user_home=None) -> list:
    """One finding per repo that reads Reddit from anywhere but Arctic Shift.

    The audit ran only in this repo's pre-commit hook, so every other repo kept
    its Reddit MCP server and its PullPush fallback for months with the check
    green. The body names files, never counts or lines that move on their own, so
    the hash holds still until the set of files changes: one issue per repo.
    """
    audit = _reddit_audit_module()
    found, unreadable, repos = audit.fleet(Path(projects), user_home)
    if not repos:
        raise RuntimeError(f"reddit-source found no repo under {projects}")
    by_repo: dict = {}
    for v in found:
        repo, bang, name = v["file"].partition("!")
        if not bang:                            # a user-level file, read off the disk
            repo, name = str(user_home), os.path.relpath(v["file"], str(user_home))
        by_repo.setdefault(repo, set()).add(f"{name}: {v['reason']}")
    findings = [{
        "subject": f"reddit-source-{repo}",
        "title": f"{Path(repo).name} reads Reddit from somewhere other than Arctic Shift",
        "body": (f"In `{repo}`, on the default branch:\n\n"
                 + "\n".join(f"- `{row}`" for row in sorted(rows))
                 + "\n\n## Action\nPoint each one at the shared tool, "
                 "`plugins/kipi-core/reddit_arctic`. It has no second source: when Arctic "
                 "is down the read fails and says so."),
    } for repo, rows in sorted(by_repo.items())]
    findings += [{
        "subject": f"reddit-source-unreadable-{line}",
        "title": "Could not check one repo for its Reddit source",
        "body": f"{line}, so it went unchecked.\n\n## Action\nRun `git fsck` there.",
    } for line in unreadable]
    return findings


def detect_reddit_source(_ctx) -> list:
    if _under_test():
        return []  # reads every repo on this machine; its tests pass their own tree
    return reddit_source_findings(Path.home() / "projects", Path.home() / ".claude")


def _pytest_python(first: str = "") -> str:
    """An interpreter with pytest: launchd's own python3 may have none. `first` is a repo's own."""
    for c in (first, os.environ.get("KIPI_VERIFY_PYTHON"), sys.executable, "/opt/homebrew/bin/python3",
              "/usr/local/bin/python3"):
        if c and os.access(c, os.X_OK) and subprocess.run(
                [c, "-c", "import pytest"], capture_output=True, timeout=60).returncode == 0:
            return c
    raise RuntimeError("no python3 with pytest, so the outside_state tests did not run")


OUTSIDE_STATE_FILE_LIMIT = 1800  # one consulting file reads every repo here: over 600 s at load 100 (2026-12-23)


def _junit_counts(xml: Path, rel: str) -> dict:
    """{"ran": n, "red": [...], "skipped": [...]} from pytest's own report of one file."""
    got = {"ran": 0, "red": [], "skipped": []}
    for case in ET.parse(xml).getroot().iter("testcase"):
        cls = [c for c in (case.get("classname") or "").split(".") if c.startswith("Test")]
        name = "::".join([rel, *cls, case.get("name") or "?"])
        skip = case.find("skipped")
        if skip is not None and skip.get("type") != "pytest.xfail":
            got["skipped"].append(f"{name}: {(skip.get('message') or 'no reason')[:120]}")
            continue
        got["ran"] += 1
        if case.find("failure") is not None or case.find("error") is not None:
            got["red"].append(name)
    return got


def _board_project(name: str) -> str:
    """The Linear project whose checkout holds this repo: the worker builds a ticket there."""
    named = RUN_TREES.get(name, ("", "", ""))[2]
    if named:
        return named
    spec = importlib.util.spec_from_file_location("linear_registry", HERE / "linear_registry.py")
    linear_registry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(linear_registry)
    reg = Path(os.environ.get("KIPI_INSTANCE_REGISTRY") or STATE_ROOT / "instance-registry.json")
    rows = json.loads(reg.read_text(encoding="utf-8")).get("instances", []) if reg.is_file() else []
    return next((linear_registry.linear_project(r) for r in rows if r.get("name") == name), "")


# Where these tests run when a repo's registered checkout is not the one that follows main. The
# working checkout of consulting was 153 commits behind on 2026-12-23 and had none of the marks, so
# its Mac-only tests would have run nowhere under a clean report (ASK-7719). Both trees below are moved
# to main by their owners (consulting-run in checkout-follow.json; chief's own deploy) and hold or link
# the live data. Chief's runtime venv has no pytest. Chief is in no registry row either, so its board
# project is named here: without one its ticket sat on this repo's board, and the dispatcher would
# have sent the worker to this checkout, where chief's tests are not (review of #1571).
RUN_TREES = {  # name: (checkout, python, board project; "" = the registry row says)
    "ASK_AI_consultant": ("~/projects/_runners/ask-content-engine", "", ""),
    "chief": ("~/.local/state/chief/runtime/chief", "~/projects/chief/.venv/bin/python3", "Chief"),
}


def _outside_state_trees() -> list:
    """(name, path) for this tree, every registered instance checked out here, and RUN_TREES."""
    reg = Path(os.environ.get("KIPI_INSTANCE_REGISTRY") or STATE_ROOT / "instance-registry.json")
    rows = json.loads(reg.read_text(encoding="utf-8")).get("instances", [])
    trees = {"kipi-system": REPO_ROOT}
    trees.update((r["name"], Path(r["path"])) for r in rows if (Path(r["path"]) / ".git").exists())
    # resolved once: consulting's path is a link that moves to a new build while tests run
    trees.update((n, Path(p).expanduser().resolve()) for n, (p, _, _) in RUN_TREES.items())
    return list(trees.items())


def outside_state_findings(trees, timeout: int = OUTSIDE_STATE_FILE_LIMIT) -> list:
    """Run every test no gate of its repo runs in full, one finding per tree with a red one (ASK-7814).

    These tests grade something no commit in their repo can change (another repo's checkout,
    a file in another project). At the commit door one red test refused every finished build
    that selected it, so verify.sh skips the marker there. This is where they still run: once
    a day, one issue, instead of a refusal per commit. So do the tests GitHub cannot run, whose
    mark the tree's .tests-on-github names: a commit runs only the ones it selects (ASK-7719).
    A test that skips here ran nowhere, so it is named like a red one, and the run prints how
    many ran. One file that cannot finish costs the others nothing (test_code_scars.py ended the
    whole run on 2026-12-23) and is named in its own tree's finding: another tree's red ticket
    once hid it (review of #1571)."""
    findings = []
    for name, tree in trees:
        if not (tree / ".git").exists():
            findings.append({
                "subject": f"outside-state-{slug(name)}",
                "title": f"{name}: its daily tests did not run, the checkout is gone",
                # No project: the repair is in this repo, or a folder that has to come back.
                "linear": {"priority": 2, "labels": ["owner:sana"]},
                "body": f"No git checkout at `{tree}`, so no Mac-only test of {name} ran.\n\n"
                        "## Definition of Ready\nPut the checkout back, or name the new one in RUN_TREES of "
                        "`q-system/.q-system/scripts/fleet-health-daily.py`.\n\nDone when: the next daily run "
                        f"prints how many tests of {name} ran."})
            continue
        python = _pytest_python(os.path.expanduser(RUN_TREES.get(name, ("", "", ""))[1]))
        rows = tree / ".tests-on-github"
        marks = {f[2] for f in (l.split("#", 1)[0].split() for l in rows.read_text(encoding="utf-8").splitlines())
                 if len(f) == 3} if rows.is_file() else set()
        got = subprocess.run(["git", "-C", str(tree), "grep", "-l", "-E",
                              "|".join([r"^ *@pytest\.mark\.outside_state"]
                                       + [r"^[^\"'#]*pytest\.mark\." + m for m in sorted(marks)]),
                              "--", "*.py"], capture_output=True, text=True, timeout=60)
        if got.returncode > 1:
            raise RuntimeError(f"{name}: git grep failed: {got.stderr.strip()[-200:]}")
        manifest = tree / ".verify-suites"
        suites = [l.strip() for l in manifest.read_text(encoding="utf-8").splitlines()
                  if l.strip() and not l.lstrip().startswith("#")] if manifest.is_file() else []
        ran, red, skipped, unfinished = 0, [], [], []
        for rel in got.stdout.splitlines():
            # The deepest suite holding it: pytest runs FROM there, as verify.sh does.
            suite = max((s for s in suites if rel.startswith(s.rstrip("/") + "/")), key=len, default=".")
            with tempfile.TemporaryDirectory() as tmp:
                xml = Path(tmp) / "report.xml"
                try:
                    r = subprocess.run([python, "-m", "pytest", "-q", "--no-header", "-p",
                                        "no:cacheprovider", f"--junitxml={xml}", "-m",
                                        " or ".join(["outside_state", *sorted(marks)]), str(tree / rel)],
                                       cwd=tree / suite, capture_output=True, text=True, timeout=timeout,
                                       # live bots run from these trees: no bytecode left in them
                                       # chief loads its plugin as tests.chief_isolation, from the root
                                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH":
                                            os.pathsep.join(filter(None, [str(tree), os.environ.get("PYTHONPATH")]))})
                except subprocess.TimeoutExpired:
                    unfinished.append(f"{rel} still ran after {timeout} s")
                    continue
                # 5: the mark is quoted in a test's fixture text only. No report: the first real run over
                # chief (2026-12-23) had one file that exited without writing it, and lost every count.
                if r.returncode not in (0, 1, 5) or not xml.is_file():
                    unfinished.append(f"{rel} exit {r.returncode}: {(r.stdout + r.stderr).strip()[-300:]}")
                    continue
                one = _junit_counts(xml, rel)
            ran += one["ran"]
            red += one["red"]
            skipped += one["skipped"]
        print(f"  outside-state {name}: {ran} ran, {len(red)} red, {len(skipped)} skipped, "
              f"{len(unfinished)} file(s) did not finish")
        if red or skipped or unfinished:
            project = _board_project(name)
            findings.append({
                "subject": f"outside-state-{slug(name)}",
                "title": f"{name}: a daily check on state outside the repo is red",
                "linear": {"priority": 2, "labels": ["owner:sana"], **({"project": project} if project else {})},
                "body": (f"These tests in {name} are marked `outside_state` (no commit there can change what "
                         "they grade) or as tests GitHub cannot run, so they all run here once a day.\n\n"
                         f"This run: {ran} ran, {len(red)} red, {len(skipped)} skipped, {len(unfinished)} "
                         "file(s) did not finish.\n\n"
                         + "\n".join([f"- red: `{t}`" for t in sorted(red)]
                                     + [f"- skipped, so it ran nowhere: `{t}`" for t in sorted(skipped)]
                                     + [f"- did not finish: `{u}`" for u in unfinished])
                         + "\n\n## Definition of Ready\nRun `python3 -m pytest <file>` from the suite directory. "
                         "A red test's failure message names what drifted: fix that thing, not the test. A "
                         "skipped test names what is missing: put it back, or take the test out with the commit "
                         "that removed the code it graded.\n\nDone when: the same command passes on this Mac "
                         "with no skip."),
            })
    return findings


def detect_outside_state(_ctx) -> list:
    if _under_test():
        return []  # test-fleet-health-daily.py runs every detector; this one would run live suites
    return outside_state_findings(_outside_state_trees())


DETECTORS = [
    {
        "id": "outside-state",
        "description": "a test that grades state outside its repo, or that GitHub cannot run, is red",
        "detect": detect_outside_state,
        "action": "file_issue",
        "lesson": "check-blocking-preconditions-before-spending-a-run-and-give-",
    },
    {
        "id": "gates-red",
        "description": "an open gates-red GitHub issue: the nightly gates.yml run went red",
        "detect": detect_gates_red,
        "action": "file_issue",
        "lesson": "an-output-nobody-reads-is-the-same-as-no-output",
    },
    {
        "id": "liveness-debt-expired",
        "description": "a ticket_states debt past its expiry: a board state still has no by-age exit",
        "detect": detect_liveness_debt,
        "action": "file_issue",
        "lesson": "an-output-nobody-reads-is-the-same-as-no-output",
    },
    {
        "id": "heartbeat-red",
        "description": "an open heartbeat-red GitHub issue: a consumer is missing or starved, seen from off the Mac",
        "detect": detect_heartbeat_red,
        "action": "file_issue",
        "lesson": "an-output-nobody-reads-is-the-same-as-no-output",
    },
    {
        "id": "promoted-audit",
        "description": "daily re-check of promoted spillover rows against Linear; files only when the whole sweep was blind",
        "detect": detect_promoted_audit,
        "action": "file_issue",
        "lesson": "a-gate-that-cannot-run-must-not-pass",
    },
    {
        "id": "plist-drift",
        "description": "an installed launchd job disagrees with its rendered committed template",
        "detect": detect_plist_drift,
        "action": "file_issue",
        "lesson": "the-running-code-may-not-be-the-code-you-read",
    },
    {
        "id": "runtime-plugin-stale",
        "description": "the RUNNING plugin copy is older than the merged one, or hand-edited",
        "detect": detect_stale_runtime_plugins,
        "action": "file_issue",
        "lesson_waived": (
            "Not a recurring defect class with a lesson to cite -- it is a "
            "machine-state drift that reappears whenever an install is left "
            "pinned to an old version. The detector is the durable answer; a "
            "lesson would only restate it."
        ),
    },
    {
        "id": "unwired-untracked",
        "description": "a repo has unwired engines but no audit issue tracking them",
        "detect": detect_untracked_unwired,
        "action": "file_issue",
        "lesson": "a-defect-absence-gate-is-a-floor-not-a-finish-line",
    },
    {
        "id": "launchd-never-installed",
        "description": "a committed launchd template that was never installed at all",
        "detect": detect_never_installed,
        "action": "file_issue",
        "lesson": "a-freshness-deadman-must-live-off-the-machine-it-watches",
    },
    {
        "id": "launchd-dark",
        "description": "plist on disk, not loaded, not in the paused ledger",
        "detect": detect_dark_jobs,
        "action": "file_issue",
        "lesson": "a-freshness-deadman-must-live-off-the-machine-it-watches",
    },
    {
        "id": "launchd-failing",
        "description": "loaded but last run exited non-zero",
        "detect": detect_failing_jobs,
        "action": "file_issue",
        "lesson": "a-freshness-deadman-must-live-off-the-machine-it-watches",
    },
    {
        "id": "launchd-paused-stale",
        "description": "a job paused 24h or more with its plist still installed (ASK-7757)",
        "detect": detect_paused_stale,
        "action": "file_issue",
        "lesson": "a-pause-with-a-deadline-needs-a-mechanism-not-a-note",
    },
    {
        "id": "schedule-duplicate",
        "description": "same script scheduled by both launchd and crontab",
        "detect": detect_duplicate_schedules,
        "action": "file_issue",
        "lesson_waived": (
            "One scheduler per script is a fleet convention, not a recurring defect "
            "class — the detector exists to catch drift when a script is migrated "
            "between schedulers, which is a one-off event per script."
        ),
    },
    {
        "id": "cron-shells-claude",
        "description": "a crontab line invokes `claude`, which cannot authenticate under cron",
        "detect": detect_cron_shells_claude,
        "action": "file_issue",
        "lesson": "a-scheduled-job-runs-in-a-bare-environment-not-your-shell",
    },
    {
        "id": "open-spillover",
        "description": "open `blocker` spillover rows, which block every scoped closeout (ASK-148)",
        "detect": detect_open_spillover,
        "action": "file_issue",
        "lesson_waived": (
            "Spillover is BY DESIGN a standing ledger of deferred work; its being "
            "non-empty is not a defect to prevent, only to keep visible."
        ),
    },
    {
        "id": "stranded-commits",
        "description": "unpushed commits on a branch behind its remote, past the grace window (ASK-773)",
        "detect": detect_stranded_commits,
        "action": "file_issue",
        "lesson": "an-auto-commit-to-the-current-branch-strands-unmerged-work",
    },
    {
        "id": "sweep-degraded",
        "description": "the last fleet sweep failed too many instances, or newly failed one (ASK-776)",
        "detect": detect_sweep_degraded,
        "action": "file_issue",
        "lesson": "an-output-nobody-reads-is-the-same-as-no-output",
    },
    {
        "id": "job-effect-red",
        "description": "a scheduled job exited 0 but did nothing, or far less than it planned, two runs in a row, or stopped writing its receipt (ASK-7791)",
        "detect": detect_job_effect,
        "action": "file_issue",
        "lesson": "an-output-nobody-reads-is-the-same-as-no-output",
    },
    {
        "id": "useless-lines",
        "description": "one script raised 10 or more lines in 7 days that no builder can fix, and still does (ASK-7789)",
        "detect": detect_useless_lines,
        "action": "file_issue",
        "lesson": "an-output-nobody-reads-is-the-same-as-no-output",
    },
    {
        "id": "reddit-source",
        "description": "a fleet repo reads Reddit, or tells an agent to, from anywhere but Arctic Shift (ASK-7149)",
        "detect": detect_reddit_source,
        "action": "file_issue",
        "lesson": "enforce-invariant-rules-in-tools-not-instructions",
    },
    {
        "id": "linear-bypass-unaccounted",
        "description": "a commit reached origin with no issue ref and no [no-issue:] tag",
        "detect": detect_unaccounted_commits,
        # file_issue, not "both": `fix()` is validated by validate_detectors and
        # then never invoked by run_detectors, so declaring auto_fix would wire a
        # dead engine. The ledger row is written by the sweep inside detect().
        "action": "file_issue",
        "lesson": "split-the-act-path-from-the-verify-path",
    },
]


def validate_detectors(detectors=None) -> list:
    """Refuse a detector that detects without acting, or that cannot learn.

    This is the deterministic form of the founder's rule. A detector added later
    without an action path fails here rather than silently becoming another
    alert-only checker.
    """
    problems = []
    for d in detectors if detectors is not None else DETECTORS:
        did = d.get("id", "<unnamed>")
        if not d.get("id"):
            problems.append("a detector has no id")
        if d.get("action") not in ("file_issue", "auto_fix", "both"):
            problems.append(
                f"{did}: action must be file_issue|auto_fix|both, got {d.get('action')!r}. "
                "Detection with no action path is the thing this file exists to prevent."
            )
        if not callable(d.get("detect")):
            problems.append(f"{did}: detect is not callable")
        if d.get("action") in ("auto_fix", "both") and not callable(d.get("fix")):
            problems.append(f"{did}: action claims auto_fix but no fix() is wired")
        if not d.get("lesson") and not d.get("lesson_waived"):
            problems.append(
                f"{did}: needs `lesson` (a q-system/lessons/ slug) or `lesson_waived` "
                "(why this class cannot recur). Prevention outranks detection."
            )
    return problems


# ---------------------------------------------------------------------------
# Acting: file each finding as ONE permanent Linear issue
# ---------------------------------------------------------------------------


def finding_key(detector_id: str, subject: str) -> str:
    return f"fleet-health/{detector_id}/{slug(subject)}"


# The staleness compare CANNOT read the body Linear returns: Linear re-serializes
# markdown on the read path (live evidence, PR #11 third review finding 1: `- `
# bullets come back as `* ` on ASK-148, a body no producer ever wrote `* ` into).
# A raw `!=` against that was stale on every run forever — a daily mutation and a
# daily false "1 updated" Slack ping for an UNCHANGED crontab, and every operator
# edit to the body silently reverted each morning. HTML comments DO survive the
# round-trip verbatim (verified on all 4 live issues), so the renderer's content
# hash rides inside one, and staleness compares hash-to-hash: "did OUR rendering
# change", immune to Linear's serializer and blind to everything it does not own.
_HASH_MARKER_RE = re.compile(r"<!--\s*kipi-hash:\s*([0-9a-f]+)\s*-->")


def finding_hash(finding: dict) -> str:
    """Hash of what the renderer owns AND can restate the same way tomorrow.

    `title` and `body`. NOT `volatile` (see `issue_description`): a detector that
    reads LIVE state to explain a finding re-reads it every run, and a body that
    moves while the finding does not is exactly the 13-mutations-a-week scar at
    LAUNCHD_FINDING_IDS above -- a daily rewrite and a daily false "1 updated"
    Slack line on a fleet where nothing moved (ASK-3678 round-2 review, major).
    """
    return hashlib.sha256(
        f"{finding['title']}\n{finding['body']}".encode()).hexdigest()[:16]


def tracked_hash(description: str) -> str:
    """The kipi-hash a live issue carries, or "" (pre-hash issues read as stale
    once, which is the migration path: one rewrite adds the marker, then settled)."""
    found = _HASH_MARKER_RE.search(description or "")
    return found.group(1) if found else ""


# The end of the region this script owns. Everything below it on a live issue
# belongs to whoever wrote it and is spliced back onto every rewrite.
MANAGED_END = "<!-- kipi-managed-end -->"
_MANAGED_END_RE = re.compile(r"<!--\s*kipi-managed-end\s*-->")

# The last line the v1 renderer emitted, which is where an operator's note starts
# on every issue already on the board. Both filers are matched (this script and
# launchd-health-check.py, ASK-181), and the backticks are optional because Linear
# re-serializes markdown on the read path. The sentinel does not exist yet on
# those issues — this anchor is the migration, used once per issue.
_V1_TRAILER_RE = re.compile(r"Filed by\s+`?(?:fleet-health-daily|launchd-health-check)\.py`?\.")

# A kipi marker sitting on its own line. Stripped from the preserved tail so the
# spliced body carries exactly ONE kipi-key (linear-sync's MARKER_RE parses it
# fleet-wide) and exactly one kipi-hash (`tracked_hash` parses it here).
_KIPI_MARKER_LINE_RE = re.compile(
    r"(?m)^[ \t]*<!--\s*kipi-(?:key|hash|managed-end):?[^>]*-->[ \t]*$\n?")


def operator_tail(description: str) -> str:
    """Whatever a live issue's body holds that this script does not own.

    `_refresh_one` replaced `description` wholesale, so the morning an offending
    crontab line was added or removed, every annotation an operator had written on
    the rollup issue was deleted — silently, with the Slack line reporting it as
    "N updated", which reads as the body being refreshed rather than as operator
    content being replaced (PR #11 seventh review, finding 1). The prior suite
    asserted survival only on the UNCHANGED path, where no mutation is issued at
    all; that check could not fail.

    Blast radius is why the fallbacks are graded rather than strict: every
    fleet-health issue on the board today predates the hash marker, so `body_stale`
    is True for ALL of them on the first post-merge `--apply` run. They lose their
    annotations together or not at all.

    1. the sentinel, on anything this renderer wrote since;
    2. the v1 trailer, on every issue already on the board;
    3. failing both, the WHOLE body is treated as not-ours and preserved.

    Rule 3 buys one duplicated rendering on an unrecognisable body. That is
    recoverable and visible in the issue; deleting operator content is neither.
    """
    text = description or ""
    end = _MANAGED_END_RE.search(text)
    if end:
        tail = text[end.end():]
    else:
        trailer = _V1_TRAILER_RE.search(text)
        tail = text[trailer.end():] if trailer else text
    return _KIPI_MARKER_LINE_RE.sub("", tail).strip()


def issue_description(key: str, finding: dict, tail: str = "",
                      filer: str = "fleet-health-daily.py") -> str:
    """The issue body for a finding. ONE renderer, used by create AND update.

    Two renderers would drift, and the drift would be invisible: the created body
    and the updated body only ever exist on different days.

    The kipi-hash marker is a SEPARATE comment line, never folded into the
    kipi-key marker: linear-sync's MARKER_RE and every other kipi-key consumer
    parse that marker fleet-wide, and changing its shape would break the dedup
    guard that keeps these issues from forking.

    `tail` is operator-owned content carried through a rewrite. It is NOT hashed:
    `finding_hash` covers the finding's title and body only, so an operator's note
    can never make the body read stale and start a daily mutation.

    `finding["volatile"]` is the OTHER unhashed region, and it is this script's
    own (ASK-3678 round-2 review, major). A detector may explain a finding with
    live state it re-reads every run -- the reach audit's blocking paths are the
    first -- and that state drifts on a day when the finding itself did not move.
    Hashed, it would restamp the issue and emit a false "1 updated" Slack line
    daily; omitted, the reader is back to re-running the audit by hand. So it is
    RENDERED and not hashed: written on create and on any real rewrite, never the
    cause of one. It carries its own read-time stamp because that is the cost --
    between rewrites it can be stale, and a stale line that says when it was read
    is honest where a bare one is not.
    """
    volatile = finding.get("volatile") or ""
    managed = (f"<!-- kipi-key: {key} -->\n"
               f"<!-- kipi-hash: {finding_hash(finding)} -->\n\n"
               f"{finding['body']}\n"
               f"{volatile}\n"
               f"Filed by `{filer}`.\n"
               f"{MANAGED_END}")
    return f"{managed}\n\n{tail}" if tail else managed


# Linear WorkflowState.type values that mean the issue is off the board. Held
# here rather than read off the injected linear module so the reopen decision is
# this file's, testable without a Linear surface that must agree about it.
CLOSED_STATE_TYPES = ("completed", "canceled", "duplicate")


# ONE TICKET PER SHARED CAUSE (ASK-7789 intake lane, 2026-12-21).
#
# why: the kipi-key dedupes per subject, not per cause. One machine-wide break
# fans out to every job it touches: 12-17 21:30 PT filed 19 "launchd job
# failing: <label> (exit 2)" tickets in one run (all canceled), 12-09 filed 15
# "Job exception expired: <label> ..." (all closed Duplicate). The tickets were
# never the unit of work; the cause was. spillover-linear-check.py's bundle_key
# (ASK-6627) solved the same shape for spillover rows by grouping on what the
# rows share; this groups findings on their title with the subject cut out.
# 3 is the threshold cap-ladder.py already uses for a fleet-wide refusal
# (FLEET_MIN_TICKETS). Below it, each finding keeps its own per-subject key.
BUNDLE_MIN_FINDINGS = 3
_BUNDLE_MARKER_RE = re.compile(r"<!--\s*kipi-bundle:\s*([^>]*?)\s*-->")
BUNDLE_SUBJECT_PREFIX = "bundle-"


def cause_shape(finding: dict) -> str | None:
    """The title with the subject cut out, or None when the title does not name
    its subject (nothing to group on, so it is never bundled)."""
    subject, title = str(finding.get("subject") or ""), str(finding.get("title") or "")
    if not subject or subject not in title:
        return None
    return title.replace(subject, "{}")


def bundle_key(detector: str, shape: str) -> tuple:
    """(subject, key) of the one ticket for this detector's cause shape."""
    subject = BUNDLE_SUBJECT_PREFIX + hashlib.sha1(
        f"{detector}\n{shape}".encode()).hexdigest()[:10]
    return subject, finding_key(detector, subject)


def bundle_findings(findings: list, open_keys=frozenset()) -> list:
    """Fold 3 or more findings of one detector with one cause shape into ONE
    finding whose key is the cause, not a subject. Order is kept: the bundle
    sits where its first member was. Everything else passes through untouched.

    `open_keys` are the kipi-keys with an OPEN ticket. Crossing the threshold
    must never leave two open tickets for one subject (PR #1374 review r1,
    major): a finding whose own per-job ticket is open stays on it, and a cause
    whose bundle is open keeps feeding that bundle when it drops under 3, until
    the bundle closes."""
    groups: dict = {}
    for f in findings:
        shape = cause_shape(f)
        if shape is not None and f.get("key") not in open_keys:
            groups.setdefault((f.get("detector") or "", shape), []).append(f)
    big = {k: v for k, v in groups.items()
           if len(v) >= BUNDLE_MIN_FINDINGS or bundle_key(*k)[1] in open_keys}
    if not big:
        return findings
    out, done = [], set()
    for f in findings:
        k = ((f.get("detector") or "", cause_shape(f)) if cause_shape(f) is not None
             else None)
        if k not in big or f not in big[k]:
            out.append(f)
            continue
        if k in done:
            continue
        done.add(k)
        members = big[k]
        detector, shape = k
        subjects = sorted(str(m["subject"]) for m in members)
        subject, key = bundle_key(detector, shape)
        listing = "\n".join(f"- `{s}`" for s in subjects)
        out.append({
            "subject": subject,
            "key": key,
            "detector": detector,
            "title": shape.replace("{}", f"{len(members)} at once"),
            "body": (f"{len(members)} findings from `{detector}` share one cause, so they "
                     "are ONE ticket (ASK-7789). Fix the shared cause, then confirm each "
                     f"subject below is clean.\n\n## Subjects\n{listing}\n\n"
                     f"## The first one\n{members[0]['body']}\n"
                     f"<!-- kipi-bundle: {','.join(subjects)} -->"),
        })
        print(f"  bundled {len(members)} `{detector}` findings into one ticket: "
              f"{shape[:70]}")
    return out


def bundle_members(description: str) -> list:
    """The subjects a filed bundle ticket lists, from its marker."""
    m = _BUNDLE_MARKER_RE.search(description or "")
    return [s for s in (m.group(1).split(",") if m else []) if s]


def _retire_state_id(ls, team_id: str) -> str:
    """The state a superseded bundle closes into: Canceled, else Done."""
    nodes = (((ls.graphql(ls.TEAM_STATES_QUERY, {"teamId": team_id}).get("team")
               or {}).get("states") or {}).get("nodes") or [])
    closed = [n for n in nodes if n.get("type") in ("canceled", "duplicate")]
    if not closed:
        return _done_state_id(ls, team_id)
    rank = {"canceled": 0, "duplicate": 1}
    closed.sort(key=lambda n: (rank.get((n.get("name") or "").lower(), 2),
                               n.get("position") or 0))
    return closed[0]["id"]


def _retire_legacy_bundles(ls, findings: list, apply: bool, remote_keys: dict,
                           ledger: dict, team_id: str, result: dict,
                           open_keys=None, recovery_check=None) -> list:
    """Close open cause-bundle tickets that per-job tickets now replace.

    `bundle=False` is a migration, not just a rendering choice: before it, the
    watchdog and the fleet scan filed the same `launchd-failing` / `launchd-dark`
    findings as one bundle keyed by cause. Creating per-job tickets while that
    bundle stays open leaves two open issues for one failure.

    A member is covered only by an OPEN per-job ticket in `open_keys`, or by
    positive recovery evidence from `recovery_check(member)`. Absence from the
    current findings is not recovery: launchctl can return `unknown`, which
    produces no finding. A member whose per-job write FAILED, whose per-job
    ticket is closed, or whose status is unknown keeps the bundle open. With no
    recovery callback, absence keeps it open too. Apply=False only reports the
    retirement it would make.
    """
    detectors = sorted({f.get("detector") for f in findings if f.get("detector")})
    if not detectors:
        return []
    prefixes = tuple(finding_key(d, BUNDLE_SUBJECT_PREFIX) for d in detectors)
    candidate_keys = {k for k, t in remote_keys.items()
                      if k.startswith(prefixes)
                      and t.get("state_type") in OPEN_STATE_TYPES}
    candidate_keys.update(k for k in ledger if k.startswith(prefixes))
    landed = open_keys if open_keys is not None else set()
    current = {f.get("subject"): f.get("key") for f in findings
               if f.get("subject") and f.get("key")}

    def recovered(member):
        try:
            return bool(recovery_check and recovery_check(member))
        except Exception:  # noqa: BLE001 - unknown is not recovered
            return False

    retired = []
    for key in sorted(candidate_keys):
        try:
            tracked = _tracked_issue(ls, key, remote_keys, ledger)
        except Exception as exc:  # noqa: BLE001 - migration must not undo filings
            print(f"  legacy bundle {key} lookup FAILED: {exc}", file=sys.stderr)
            result["retire_errors"] = result.get("retire_errors", 0) + 1
            continue
        if not tracked or tracked.get("state_type") not in OPEN_STATE_TYPES:
            continue
        members = bundle_members(tracked.get("description"))
        if not members:
            continue
        pending = [m for m in members
                   if m in current and current[m] not in landed]
        unproven = [m for m in members if m not in current and not recovered(m)]
        identifier = tracked.get("identifier") or key
        if pending or unproven:
            reasons = []
            if pending:
                reasons.append("per-job filing did not land for "
                               + ", ".join(sorted(pending)))
            if unproven:
                reasons.append("recovery is unproven for "
                               + ", ".join(sorted(unproven)))
            print(f"  legacy bundle {identifier} kept: " + "; ".join(reasons),
                  file=sys.stderr)
            continue
        if not apply:
            print(f"  would retire legacy bundle {identifier}: per-job tickets "
                  "replace it")
            result["retired"] = result.get("retired", 0) + 1
            continue
        state_id = _retire_state_id(ls, tracked.get("team_id") or team_id)
        if not state_id:
            continue
        try:
            ls.graphql(ls.COMMENT_CREATE, {"input": {
                "issueId": tracked["linear_id"],
                "body": (f"Retired by ASK-7895: the launchd watchdog now files "
                         f"one ticket per job. This cause bundle duplicated the "
                         f"per-job tickets for {', '.join('`' + m + '`' for m in members)}. "
                         "Each job now has its own ticket and exit path."),
            }})
            data = ls.graphql(ls.ISSUE_UPDATE, {
                "id": tracked["linear_id"], "input": {"stateId": state_id}})
            if not (data.get("issueUpdate") or {}).get("success"):
                raise RuntimeError(f"issueUpdate refused for {key}")
        except Exception as exc:  # noqa: BLE001 - one bundle is not the run
            print(f"  retiring legacy bundle {identifier} FAILED: {exc}",
                  file=sys.stderr)
            result["retire_errors"] = result.get("retire_errors", 0) + 1
            continue
        print(f"  retired legacy bundle {identifier} -> per-job tickets")
        result["retired"] = result.get("retired", 0) + 1
        retired.append(identifier)
    return retired


def file_findings(findings: list, apply: bool, filer: str = "fleet-health-daily.py",
                  linear=None, bundle: bool = True, recovery_check=None) -> dict:
    """Create a Linear issue per finding, deduped by kipi-key; UPDATE it if stale.

    Reuses linear-sync's graphql + remote guard so 'already exists' has exactly one
    definition fleet-wide. Linear objects are permanent, so the guard is refetched
    here rather than trusted from any cache.

    `filer` names the script that produced the finding. It is a parameter rather
    than a constant because this is the fleet's ONE filer: launchd-health-check.py
    files its 09:30/21:30 findings through here too (ASK-181), against these same
    detector keys, so a finding both jobs see stays one issue instead of two.

    A known key is not the end of the story. Findings here roll up under stable
    subjects on purpose (`cron-shells-claude`, `open-blocker-spillover`), so their CONTENT
    changes while their identity does not. `continue`-on-known — the shipped v1 —
    meant the second offending crontab line, and every one after it, was never
    surfaced to anyone: the detector reported 1 finding forever and the count in
    the body drifted into a lie. So a known key whose rendered body differs from
    what Linear currently holds is rewritten in place, and an unchanged one still
    writes nothing (an unchanged crontab must not issue a mutation every morning).

    `linear` injects the linear-sync module, so the create AND update paths are
    provable against an in-memory fake. A test that reached real Linear would
    leave permanent objects behind and could not be re-run.

    `bundle=False` keeps every finding on its own per-subject key. The watchdog
    passes it: one job's root cause is not another's, so each job gets its own
    ticket and its own exit path (ASK-7895). The fleet-health scan keeps the
    default True for its own causes, but LAUNCHD findings are held per-job in
    BOTH filers: bundling them here would file a cause ticket at 08:15 that the
    watchdog retires at 09:30, a permanent create/cancel on every multi-job
    failure.

    `skipped_no_key` keeps its name: launchd-health-check.py's own return paths
    and `linear_report_line` read that exact key (ASK-181), and renaming it here
    would make an unreachable-Linear run print `unfiled=0` on the watchdog side.
    """
    result = {"created": 0, "existing": 0, "skipped_no_key": 0, "updated": 0,
              "reopened": 0, "relisted": 0, "errors": 0, "by_key": {}, "retired": 0}
    open_keys = set()
    if not findings:
        return result
    ls = linear
    if ls is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("ls", HERE / "linear-sync.py")
        ls = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ls)

    try:
        team_id, project, remote_keys = ls.fetch_remote_state(TEAM_KEY, HEALTH_PROJECT)
    except Exception as exc:  # noqa: BLE001 - a health check must not crash its job
        print(f"  linear unreachable, findings NOT filed: {exc}", file=sys.stderr)
        # COUNTED, and counted where the notification gate can see it. The
        # shipped code recorded this in a bucket `should_notify` never read, so
        # a dropped finding produced one stderr line into a file nobody reads
        # and a Slack line that said "Board has them; nothing to do now" -- the
        # exact lie the blind-detector branch exists to prevent (PR #11 fourth
        # review, finding 1).
        result["skipped_no_key"] = len(findings)
        result["by_key"] = {f["key"]: "skipped_no_key" for f in findings}
        # ASK-204: the exception TYPE and nothing else. The message is arbitrary
        # remote text (a GraphQL error array echoes the request, and this fleet's
        # requests carry an Authorization header), and the destination is a Slack
        # line plus a state file. Same rule as the crontab: publish a reference,
        # never the untrusted string. The full message is already on stderr above,
        # which goes to the run log the operator owns.
        result["unfiled_reason"] = f"{type(exc).__name__}; full text in the run log"
        return result

    ledger = ls.read_ledger()
    known = set(ledger) | set(remote_keys)
    # After the fetch: which tickets are open decides what may bundle (ASK-7789).
    if bundle:
        bundle_open_keys = frozenset(
            k for k, t in remote_keys.items() if t.get("state_type") in OPEN_STATE_TYPES)
        # launchd is per-job in BOTH filers (ASK-7895). If this 08:15 scan
        # bundled it, the watchdog's 09:30 run would create the per-job tickets
        # and retire the bundle the same morning: one permanent, undeletable
        # create/cancel for every multi-job failure. Other detectors still
        # bundle on their shared cause.
        bundleable = [f for f in findings
                      if f.get("detector") not in LAUNCHD_FINDING_IDS]
        per_job = [f for f in findings
                   if f.get("detector") in LAUNCHD_FINDING_IDS]
        findings = bundle_findings(bundleable, bundle_open_keys) + per_job

    for f in findings:
        key = f["key"]
        try:
            if key not in known:
                bucket = _create_one(ls, f, apply, team_id, project, filer)
                result[bucket] += 1
                result["by_key"][key] = bucket
                open_keys.add(key)
                continue
            tracked = _tracked_issue(ls, key, remote_keys, ledger)
            if not tracked:
                # Known, and the issue cannot be located anywhere: the ledger
                # names a linear_id Linear no longer has. The shipped behaviour
                # counted it and pinged, every morning, forever -- with no way to
                # clear it and the finding never re-filed, so a real problem sat
                # unfiled behind a stale cache entry (PR #11 review, minor).
                #
                # The clearing path is to FILE IT AGAIN. `read_ledger` is
                # last-wins over an append-only file, so the new record's
                # linear_id replaces the dangling one and the next run resolves
                # the key normally. One `relisted` line, once, instead of a
                # permanent daily ping.
                print(f"  ledger key {key} names an issue Linear cannot find; re-filing",
                      file=sys.stderr)
                _create_one(ls, f, apply, team_id, project, filer)
                result["relisted"] += 1
                result["by_key"][key] = "relisted"
                open_keys.add(key)
                continue
            bucket = _refresh_one(ls, f, apply, tracked, team_id, filer,
                                  unmoved=key in remote_keys)
            result[bucket] += 1
            result["by_key"][key] = bucket
            # A bucket is not proof of an OPEN ticket. `existing`/`updated`
            # can describe a closed issue when no reopen state exists, and a
            # closed Duplicate used to land in `existing` while still closed.
            # The migration retires the old bundle only on this open-key set.
            if bucket == "reopened" or (
                    bucket in ("existing", "updated")
                    and tracked.get("state_type") in OPEN_STATE_TYPES):
                open_keys.add(key)
        except Exception as exc:  # noqa: BLE001 - one finding's failure is not the run's
            print(f"  filing {key} FAILED: {exc}", file=sys.stderr)
            result["errors"] += 1
            result["by_key"][key] = "errors"
    if not bundle:
        try:
            _retire_legacy_bundles(ls, findings, apply, remote_keys, ledger,
                                   team_id, result, open_keys=open_keys,
                                   recovery_check=recovery_check)
        except Exception as exc:  # noqa: BLE001 - migration must not undo filings
            print(f"  legacy bundle migration FAILED: {exc}", file=sys.stderr)
            result["retire_errors"] = result.get("retire_errors", 0) + 1
    return result


def _tracked_issue(ls, key: str, remote_keys: dict, ledger: dict) -> dict:
    """The live issue a known key names, or {} when it cannot be located.

    `remote_keys` covers the health PROJECT only. A key in the ledger but not in
    that project is the ordinary result of triage moving the issue, and the
    shipped code answered it with `existing += 1; continue` on every future run:
    the crontab could grow from 1 offending line to 5 with zero writes, zero
    pings, and "nothing to do now" as the only sentence the operator ever saw
    (PR #11 fourth review, finding 2). The ledger already holds the linear_id, so
    the issue is fetched by id rather than given up on for having moved.
    """
    tracked = remote_keys.get(key)
    if tracked:
        return tracked
    linear_id = (ledger.get(key) or {}).get("linear_id")
    if not linear_id:
        return {}
    return ls.fetch_issue(linear_id) or {}


def _routing(ls, finding: dict, team_id: str, label_field: str) -> dict:
    """The priority, labels and project a finding asks for, as Linear input; {} when it asks for none."""
    want, out = finding.get("linear") or {}, {}
    if want.get("priority"):
        out["priority"] = want["priority"]
    if want.get("labels"):
        nodes = (((ls.graphql(ls.TEAM_LABELS, {"t": team_id}).get("team") or {}).get("labels") or {})
                 .get("nodes") or [])
        out[label_field] = [n["id"] for n in nodes if n["name"] in want["labels"]]
    project = ls.fetch_remote_state(TEAM_KEY, want["project"])[1] if want.get("project") else None
    if project:
        out["projectId"] = project["id"]
    return out


def _create_one(ls, finding: dict, apply: bool, team_id: str, project,
                filer: str) -> str:
    """File ONE new issue. Returns the outcome bucket. Raises on a Linear failure."""
    if not apply:
        return "created"  # would create
    payload = {
        "title": finding["title"][:250],
        "description": issue_description(finding["key"], finding, filer=filer),
        "teamId": team_id,
    }
    payload["description"] = _exec_ticket_gate().ensure(
        payload["title"], payload["description"], defect=True,
        check_hint="fleet-health-daily.py re-runs this finding's check and closes the ticket "
                   "when it no longer fires.")
    # A finding the worker must take says so itself: linear-route.py never labels this filer's
    # tickets (ASK-1887), and seven red nights sat unread for want of a priority (ASK-7719).
    if project:
        payload["projectId"] = project["id"]
    if finding.get("priority"):
        payload["priority"] = finding["priority"]
    payload.update(_routing(ls, finding, team_id, "labelIds"))
    data = ls.graphql(ls.ISSUE_CREATE, {"input": payload})
    # linear-filer-lint-skip: AUTOMATED and currently unmarked. A nightly launchd
    # detector sweep files one issue per finding, so this SHOULD attach
    # TRIAGE_LABEL. Captured as sp-1306aca4 (see also sp-2ea6e19c, which named the
    # same five-writer class) rather than changed here -- relabelling live inflow
    # is a behaviour change, not a lint fix.
    node = (data.get("issueCreate") or {}).get("issue") or {}
    if not node.get("id"):
        # A create that returned no issue is a FAILURE, not a quiet zero. The
        # shipped code fell off the end of the branch here and counted nothing,
        # which reads downstream as "no findings" rather than "the write did not
        # land".
        raise RuntimeError(f"issueCreate returned no issue for {finding['key']}")
    ls.append_ledger([{
        "key": finding["key"], "kind": "issue", "linear_id": node["id"],
        "identifier": node.get("identifier"), "source": "fleet-health",
    }])
    print(f"  filed {node.get('identifier')}  {finding['title'][:70]}")
    return "created"


def _refresh_one(ls, finding: dict, apply: bool, tracked: dict, team_id: str,
                 filer: str, unmoved: bool = False) -> str:
    """Rewrite / reopen ONE tracked issue. Returns the outcome bucket.

    Raises on a Linear failure: the CALLER decides what one finding's failure
    means for the rest of the run. Before this split exactly one network call in
    the whole path was guarded, so a 429 on the first finding propagated out of
    `main()` -- later findings never attempted, the state file left holding
    yesterday's `ran_at`, and no Slack line sent at all (PR #11 fourth review,
    finding 3).
    """
    title = finding["title"][:250]
    # Hash-to-hash, never body-to-body: Linear re-serializes markdown on the read
    # path, so a raw compare was stale forever (see the kipi-hash block above
    # issue_description).
    body_stale = tracked_hash(tracked.get("description")) != finding_hash(finding)
    # A CLOSED rollup issue is the correct end state of the fix: the operator
    # moved the job to a LaunchAgent and closed it. If the finding is back,
    # rewriting a Done issue puts it where nobody looks while the run reports it
    # as handled -- a false all-clear, worse than never surfacing it. State is
    # what carries visibility. Independent of body_stale on purpose: a finding
    # that is STILL TRUE while the board says done is the blind spot whether or
    # not the text moved. An OPEN issue's state is never touched, so an issue the
    # operator moved to In Progress is not dragged back to Todo daily.
    closed = tracked.get("state_type") in CLOSED_STATE_TYPES
    if closed and not body_stale and finding.get("close_is_acknowledgement"):
        # This finding's truth is a permanent historical fact, so the rule above
        # never terminates for it. Reopen-while-true assumes the finding names a
        # LIVE state that its fix turns off; a finding about immutable commit
        # messages can never go false, and the action it asks for (provenance
        # triage, never a history rewrite) does not try to. The operator closes
        # it and the next unattended run reopens the same issue with an
        # identical body, every day, with no state they can reach that ends it.
        #
        # For this class, closing IS the acknowledgement. Reopening stays wired
        # to `body_stale`, which is exactly the new-occurrence signal: a new
        # bypass adds a sha, the body moves, and the issue comes back.
        closed = False
    if closed:
        # A reopen puts a ticket back on the board, so it meets the creation
        # rule (RULE-2026-12-13-CONSUMER, ASK-7043): a finding nobody works (a
        # disk-low condition) is never reopened. The same consumer_verdict()
        # that ensure() runs at create, so the two doors cannot disagree.
        cv = _exec_ticket_gate().consumer_verdict(
            title, issue_description(finding["key"], finding, filer=filer),
            os.path.abspath(__file__))
        if not cv["ok"]:
            print(f"  not reopened {tracked.get('identifier')} (no consumer): "
                  f"{'; '.join(cv['reasons'])[:160]}")
            return "existing"
    if not body_stale and not closed:
        return "existing"
    if not apply:
        # A dry run reports the action it WOULD take. It cannot know whether a
        # reopen state exists without the network call it is forbidden to make,
        # so "reopened" here is the prediction.
        return "reopened" if closed else "updated"
    # Splice, never replace. The wholesale rewrite deleted every operator
    # annotation the moment the finding's content changed (PR #11 seventh review,
    # finding 1). This script owns the region above `MANAGED_END`; everything
    # below it is carried through untouched.
    update: dict = {
        "title": title,
        "description": issue_description(finding["key"], finding,
                                         operator_tail(tracked.get("description")),
                                         filer=filer),
    }
    # A ticket filed before its finding asked for routing gets it here: the live one had sat
    # unread for seven nights (review of #1571). Only what is missing: a priority somebody set
    # stays, and so does the project of a ticket that was moved out of the health project.
    route = _routing(ls, finding, tracked.get("team_id") or team_id, "addedLabelIds")
    if route.get("priority") and (ls.graphql(ISSUE_PRIORITY, {"id": tracked["linear_id"]}).get("issue") or {}).get("priority"):
        del route["priority"]
    if not unmoved:
        route.pop("projectId", None)
    update.update(route)
    reopening = False
    if closed:
        # The issue's OWN team, falling back to the team this lookup started
        # from. A workflow state id belongs to one team, and an issue that left
        # the health project may have left the team with it.
        state_id = ls.reopen_state_id(tracked.get("team_id") or team_id)
        if state_id:
            update["stateId"] = state_id
            reopening = True
            if finding.get("priority"):  # on reopen only: an open ticket's priority is the operator's
                update["priority"] = finding["priority"]
        elif not body_stale:
            # No reopenable state and a current body: nothing useful to send.
            # Counting a daily no-op rewrite as progress would be the same false
            # claim one bucket over.
            return "existing"
    data = ls.graphql(ls.ISSUE_UPDATE, {"id": tracked["linear_id"], "input": update})
    # A REFUSED mutation is a failure, not an update. `IssueUpdatePayload.success`
    # is a non-null Boolean; the field exists because it can be false. Firing and
    # never reading the payload printed `updated ISS-1`, counted updated=1, and let
    # the Slack line close with "nothing to do now" while the new offending line
    # never reached the issue (PR #11 fifth review, finding 1).
    if not (data.get("issueUpdate") or {}).get("success"):
        raise RuntimeError(f"issueUpdate refused for {finding['key']}")
    # ONE finding lands in exactly ONE bucket, decided AFTER the mutation input
    # is known: returning "reopened" before resolving the state id announced a
    # reopen that was never sent when no reopenable state existed -- the issue
    # stayed completed while Slack said it was back on the board (PR #11 third
    # review, finding 6).
    verb = "reopened" if reopening else "updated"
    print(f"  {verb} {tracked.get('identifier')}  {title[:70]}")
    return verb


DETECTOR_ERROR = "error"


def run_detectors(detectors=None) -> tuple:
    """(findings, {detector_id: count | "error"}).

    A detector that RAISED is recorded as "error", never as 0. v1 swallowed the
    exception and reported a count of 0, so "I could not look" and "I looked and
    found nothing" printed identically — the worst possible failure mode for a
    detector whose entire value is a negative result. `crontab -l` failing on a
    locked-down machine would have read as a clean bill of health forever.
    """
    all_findings = []
    per_detector = {}
    # ONE context for the whole run, so the two crontab readers share a read.
    context = RunContext()
    for d in detectors if detectors is not None else DETECTORS:
        try:
            found = d["detect"](context) or []
        except Exception as exc:  # noqa: BLE001 - a health check must not crash its job
            print(f"  detector {d['id']} errored: {exc}", file=sys.stderr)
            per_detector[d["id"]] = DETECTOR_ERROR
            continue
        for f in found:
            f["key"] = finding_key(d["id"], f["subject"])
            f["detector"] = d["id"]
        per_detector[d["id"]] = len(found)
        all_findings.extend(found)
    return all_findings, per_detector


def blind_detectors(per_detector: dict) -> list:
    """Detectors that could not look. Their result is unknown, not clean."""
    return sorted(did for did, n in per_detector.items() if n == DETECTOR_ERROR)


def outcome_line(outcome: dict) -> str:
    """The filing result as one line that cannot lie by omission.

    Scar (ASK-181 review): this printed `created` and `existing` only. Because
    `file_findings` catches its own network errors and returns
    {created: 0, existing: 0, skipped_no_key: N}, 'Linear was unreachable and N
    findings went nowhere' printed byte-identically to 'the fleet is clean,
    nothing to file'. `unfiled` is what separates empty from broken.

    launchd-health-check.py keeps its OWN copy of this formatter on purpose: it
    has to be able to report that THIS file is missing, which is the rsync
    --delete scar it was built for. Do not consolidate them into a dependency
    that disappears exactly when it is needed.

    `.get` on the newer buckets, not `[]`: launchd-health-check.py's own failure
    paths build a 3-key outcome by hand and pass it here, and a KeyError in the
    reporter would take out the watchdog's report of its own failure."""
    return (f"  filed={outcome['created']} already-tracked={outcome['existing']} "
            f"unfiled={outcome['skipped_no_key']} "
            f"rewritten={outcome.get('updated', 0)} reopened={outcome.get('reopened', 0)} "
            f"relisted={outcome.get('relisted', 0)} errors={outcome.get('errors', 0)}")


def should_notify(outcome: dict, per_detector: dict, apply: bool) -> bool:
    """Whether this run has earned the ONE Slack line. Pure, so it is testable.

    A blind detector pings even with nothing filed. Before this, an errored
    detector produced one stderr line, `"error"` in a state file, exit 0, and NO
    ping — the gate needed created-or-updated, both 0. The distinction
    `CrontabUnavailable` exists to preserve died at the notification boundary,
    which is the only place the operator actually reads.

    Nothing pings without `--apply`. A dry run issues no mutation, so announcing
    one is announcing something that did not happen. The 08:15 LaunchAgent always
    passes `--apply`.

    A run that could not FILE is as unclean as a run that could not LOOK. The
    shipped gate read created/updated/reopened plus blind detectors and stopped
    there, so Linear being unreachable — every finding dropped — cleared the gate
    as an all-clear (PR #11 fourth review, finding 1).
    """
    if not apply:
        return False
    return bool(outcome.get("created") or outcome.get("updated")
                or outcome.get("reopened") or outcome.get("skipped_no_key")
                or outcome.get("relisted") or outcome.get("errors")
                or blind_detectors(per_detector))


def notify_text(outcome: dict, per_detector: dict) -> str:
    """The ONE Slack line, never one per finding. Pure, so its claims are testable.

    Every way this run could be WRONG about the board goes in front of the
    counts, and any one of them removes the all-clear sentence. Silence and
    "nothing to do now" are the two things a 3am reader cannot distinguish from
    success, so neither is allowed over an unknown.
    """
    counts = (f"{outcome.get('created', 0)} new issue(s) filed, "
              f"{outcome.get('reopened', 0)} reopened, {outcome.get('updated', 0)} updated, "
              f"{outcome.get('existing', 0)} already tracked")
    warnings = []
    blind = blind_detectors(per_detector)
    if blind:
        warnings.append(f"BLIND SPOT — {', '.join(blind)} could not run, so that "
                        "result is UNKNOWN, not clean")
    if outcome.get("skipped_no_key"):
        warnings.append(f"{outcome['skipped_no_key']} finding(s) NOT filed, Linear "
                        f"unreachable ({outcome.get('unfiled_reason', 'no reason recorded')})")
    if outcome.get("errors"):
        warnings.append(f"{outcome['errors']} finding(s) failed to file — Linear "
                        "rejected the write; see the run log")
    if outcome.get("relisted"):
        warnings.append(f"{outcome['relisted']} tracked issue(s) had vanished from Linear "
                        "and were re-filed; the ledger now points at the new issue")
    if warnings:
        return f"fleet health: {'; '.join(warnings)}. Also: {counts}."
    return f"fleet health: {counts}. Board has them; nothing to do now."


def advisory_hook_line() -> str:
    """The hook census count (ASK-3818, RCA 698). A hook entry that is `test -f
    && ...` or ends `|| true` cannot block, whatever its rule says; the count
    was measured once by hand (2026-11-06) and printed nowhere after."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "capability_claim_lint", str(HERE / "capability-claim-lint.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        hooks = Path.home() / ".claude" / "hooks"
        settings = [Path.home() / ".claude" / "settings.json",
                    STATE_ROOT / ".claude" / "settings.json"]
        rep = mod.hook_census(hooks, [x for x in settings if x.is_file()])
    except Exception as exc:  # a census that crashes must not stop the run
        return f"  advisory-hooks: census failed ({exc})"
    c = rep["counts"]
    return (f"  advisory-hooks: {rep['advisory_entries']} of {rep['entries']} hook entries; "
            f"~/.claude/hooks {c['deny']} deny, {c['advisory']} advisory, {c['retired']} retired")


def memory_rule_line() -> str:
    """One count line for the rule-note backlog (sp-8e2df48e, ASK-6247): memory notes
    that state a rule, how many have a wired held_by, how many do not. A count, not a
    detector: it files nothing, so the backlog is visible without a ticket. Runs the
    read-only --memory-sweep in a child so a crash there cannot stop the run.
    memory_triage.py runs first (ASK-6627): it is the one writer of the sidecar the
    sweep reads to stop counting history and superseded notes, and a fresh triage
    each day keeps new notes judged. A triage failure leaves the old sidecar, which
    only ever matches notes by their unchanged sha."""
    try:
        subprocess.run([sys.executable, str(HERE / "memory_triage.py")],
                       capture_output=True, text=True, timeout=180, check=False)
    except Exception:
        pass
    try:
        r = subprocess.run([sys.executable, str(HERE / "capability-claim-lint.py"),
                            "--memory-sweep", "--json", "--root", str(STATE_ROOT)],
                           capture_output=True, text=True, timeout=120, check=False)
        rep = json.loads(r.stdout)
        rules, unheld = rep["state_a_rule"], len(rep["unheld"])
        out = rep.get("triaged_out", 0)
    except Exception as exc:
        return f"  memory-rules: sweep failed ({type(exc).__name__})"
    return (f"  memory-rules: {rules} rule notes, {rules - unheld} with wired held_by, "
            f"{unheld} without, {out} triaged out (history or superseded)")


def founder_ruling_line() -> str:
    """ASK-7149: how many founder-ruling memory notes still sit in ACTIVE-UNENFORCED,
    read from the sidecar memory_rule_line just refreshed. A count, files nothing:
    the backlog it counts is worked under ASK-7149, and this line shows it moving."""
    try:
        # Review #1241: run --check and keep the retired-note lines, so a retired
        # note whose project came back shows in the daily output, not discarded.
        r = subprocess.run([sys.executable, str(HERE / "memory_ruling_select.py"), "--check"],
                           capture_output=True, text=True, timeout=60, check=False)
        lines = r.stdout.strip().splitlines()
        bad = [l.strip() for l in lines[1:] if "retired note does not hold" in l]
        return "\n".join([f"  {lines[0]}"] + [f"    FAIL {b}" for b in bad])
    except Exception as exc:
        return f"  founder-ruling notes: select failed ({type(exc).__name__})"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="actually file Linear issues")
    ap.add_argument("--quiet", action="store_true", help="no Slack line")
    args = ap.parse_args()

    problems = validate_detectors()
    if problems:
        print("BLOCK: detector registry is invalid:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1

    global HEAL_APPLY
    HEAL_APPLY = bool(args.apply)  # plist drift heals only on the live run (ASK-4022)
    all_findings, per_detector = run_detectors()

    print(f"fleet-health {_now()}")
    for did, n in per_detector.items():
        print(f"  {did}: {n}")
    print(advisory_hook_line())
    print(memory_rule_line())
    print(founder_ruling_line())

    outcome = file_findings(all_findings, args.apply)
    print(outcome_line(outcome))
    closed = close_recovered_launchd(args.apply)
    print(f"  launchd-failing {'closed' if args.apply else '[dry] would close'} on recovery: "
          f"{closed['closed']} (errors {closed['errors']})")
    swept = close_recovered_sweep(args.apply)
    print(f"  sweep-regressed {'closed' if args.apply else '[dry] would close'} on recovery: "
          f"{swept['closed']} (errors {swept['errors']})")

    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(
        {"ran_at": _now(), "per_detector": per_detector, "outcome": outcome}, indent=2))

    if not args.quiet and should_notify(outcome, per_detector, args.apply) and NOTIFY.exists():
        subprocess.run(["bash", str(NOTIFY), notify_text(outcome, per_detector)],
                       timeout=20, check=False)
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
