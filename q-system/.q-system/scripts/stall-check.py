#!/usr/bin/env python3
"""stall-check.py -- an item older than the repo's p85 cycle time needs a consumer ACTION, not a name (ASK-3816).

WHY THIS EXISTS NEXT TO stall-sweep.py. stall-sweep (ASK-4019) asks of every item idle
24h: which code moves it next? It answers with a NAME. On 2026-12-11 PRs #845 and
#834 sat conflicting for 1 to 2 days while that name existed and did nothing. A named
consumer that never acts reads exactly like a working one. This check asks the other
question: did a consumer act on it inside the window? It names the consumer too, so
the line it files says who should have acted, but a name alone never passes it.

WHY p85 AND NOT A FIXED 24h. The bar is the repo's own measured pace: 85% of merged
PRs in the last 100 merged inside it. An item older than that is slower than almost
everything that did finish, so it is an outlier by the repo's own record, not by a
number someone picked. Fewer than 3 merged PRs is not a measurement
(agent-brief-constraints rule 2, n>=3): that repo reads as incomplete (exit 9),
never as clean.

THE POPULATION
  * open PRs per repo, aged from createdAt; drafts included (a draft also stalls).
  * Linear team ASK, state type "started", aged from startedAt.
  * Linear team ASK, label needs-triage, any open state, aged from createdAt.
  Tickets are measured against the POOLED p85 of every repo in the run: a ticket
  names no repo, and the pooled bar is the fleet's own pace. A ticket whose consumer
  runs nightly gets that cadence as a floor (CADENCE_H). PRs get no floor: under
  48h pr-owner leaves a PR to its opener, and that window is the one being checked.

WHAT COUNTS AS A CONSUMER ACTION (fresh = inside the last p85 window)
  * a row in the action ledger for the item (`stall-check.py record`), the one
    writer of that file. A filed execution ticket is recorded the same way.
  * a PR: its newest commit. A comment or a bot review is a flag, not an action:
    stall-sweep's own line would otherwise clear the item it flags.
  * a ticket: the newest commit on an open PR whose branch names the ticket.

THE CONSUMER'S OWN OUTCOME (ASK-7556). The per-item question above is blind to a
consumer that fails every ticket it touches: a named worker reads like a working
one. run-result rows in linear-worker.log for the last 4h are read too. 10+ runs
with over half ending pr=none, or one pre-commit check on most "edits left in"
lines, is one CONSUMER-FAILING line and, with --apply, one critical alert per
refusing check. The worker itself and cap-ladder are not changed.

EXIT
  0  nothing stalled, or (--apply) every stalled item was filed
  1  at least one stalled item, without --apply (each printed with its consumer)
  2  usage
  9  incomplete: a read failed or a repo has fewer than 3 merged PRs. What was
     read is still printed and still filed, never "could not look" read as clean.

--apply files ONE slack-notify.sh line per consumer, listing every item id
(alert-to-linear.py dedupes repeats into the open ticket), plus one critical line
for a failing consumer. Without --apply it only prints. --fixture DIR reads
captured gh/Linear JSON and an optional linear-worker.log instead of the network
and never files.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import pathlib
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

HERE = pathlib.Path(__file__).resolve().parent


def _load_probe_rules():
    """The producer's own marker and allowlist, so this reader cannot drift from the park."""
    spec = importlib.util.spec_from_file_location(
        "capability_probe_rules", HERE / "capability_block_expiry.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PROBE_RULES = _load_probe_rules()

EXIT_OK, EXIT_RED, EXIT_USAGE, EXIT_INCOMPLETE = 0, 1, 2, 9
DEFAULT_REPOS = ("assafkip/kipi-system", "assafkip/ASK_AI_consultant")
TEAM_KEY = "ASK"
TRIAGE_LABEL = "needs-triage"
ALERT_MARKER = "kipi-alert-fingerprint"
MERGED_SAMPLE = 100
MIN_SAMPLE = 3
OPEN_TYPES = ("backlog", "unstarted", "started", "triage")

# One line per consumer. Each names the code and the launchd job that moves the
# item, so a filed line tells Sana where to look, not just that something is old.
CONSUMER_PR = "pr-owner.py (com.kipi.pr-owner)"
# pr-owner.py AGE_S: a PR younger than 48h "belongs to whatever opened it". That
# window is where #845 sat CONFLICTING on 2026-12-11, so a PR in it names its opener.
# ONE string for every young PR, the branch goes to the row's note: with the branch
# in the consumer key every PR was its own filed line and its own Linear ticket
# (PR #1091 review r1, major 3).
PR_OWNER_AGE_H = 48
CONSUMER_PR_YOUNG = f"its opener; {CONSUMER_PR} takes it at {PR_OWNER_AGE_H}h"
CONSUMER_STARTED = "linear-worker.sh via kipi-dispatch.sh (com.kipi.dispatch)"
CONSUMER_ALERT = "linear-alert-triage.py (com.kipi.linear-alert-triage)"
CONSUMER_ICEBOX = "the icebox review at its due date (linear-sync.py icebox_plan)"
CONSUMER_UNRESOLVED = "unresolved: hold-label-consumers.json unreadable"
ICEBOX_LABEL = "icebox"
ICEBOX_DAYS = 30            # linear-sync.py ICEBOX_DAYS, the floor when no due date
# A consumer cannot act faster than launchd runs it. Without a floor every alert
# read stalled 2.2h after filing on a healthy night (638 of 667 items, 2026-12-11).
# Hours, from each job's plist. Keyed by job so a hold-label row's consumer gets
# its own cadence from the same table.
# capability-expiry runs every 6h, and a block with no probe takes its route on
# the first run (ASK-7912): no 14-day wait is left for this floor to cover.
# linear-owner-sweep: 1h since the founder ruling of 2026-12-21 (ASK-7444), StartInterval 3600.
JOB_CADENCE_H = {"com.kipi.linear-alert-triage": 24, "com.kipi.linear-owner-sweep": 1,
                 "com.kipi.linear-dor": 24, "com.kipi.cap-ladder": 2,
                 "com.kipi.capability-expiry": 12,
                 "com.kipi.dispatch": 0.25}
# com.kipi.stall-check StartInterval in hours; the test pins it to the plist. A
# recorded action must outlive the next run, or `record` (the remedy the filed line
# names) could never clear an item whose bar is the 2.2h pooled p85 (PR #1091 r1,
# minor 5). Two intervals, so one late run does not undo it.
RUN_INTERVAL_H = 4
# ASK-7556: the worker's own outcome, read from the log it already writes.
CONSUMER_WINDOW_H = 4
CONSUMER_MIN_RUNS = 10
CONSUMER_LOG_NAME = "linear-worker.log"
RUN_RESULT_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) run-result \S+ "
    r"session=\S+ pr=(?P<pr>\S+)\s*$")
# A run whose commit was refused for good, after its rework pass (ASK-7872). The
# mark is the worker's own, read from the file the worker sources, so the writer
# and this reader cannot drift apart again. A file without it stops this script:
# counting 0 in silence is the fault this replaced.
REFUSED_MARK_FILE = pathlib.Path(__file__).resolve().parent / "no-pr-reason-lib.sh"
REFUSED_FINAL_MARK = re.search(
    r'^REFUSED_FINAL_MARK="([^"]+)"$', REFUSED_MARK_FILE.read_text(), re.M).group(1)
REFUSED_FINAL_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) (?:WARN: )?(?P<issue>[A-Z][A-Z0-9]*-\d+): "
    + re.escape(REFUSED_FINAL_MARK) + r": (?P<why>.*)$")
# "a pre-commit hook" is commit_refused_why's name for a hook that printed no
# lefthook summary; without its own branch it was counted as a check named "a".
REFUSED_BY_RE = re.compile(r"commit refused by (a pre-commit hook|[A-Za-z0-9_.,-]+)")
# One ticket refused by a check is that build's fault; the same check on three
# tickets in the window is the check's (the worker's own ENV_SHAPE_TICKETS).
CONSUMER_MIN_REFUSED = 3
# Only a tree the worker could not clean is a failure. The refusal WARN also
# says "uncommitted edits await closeout" while the stash is still pending;
# counting that line filed a CRITICAL on a healthy fleet (ASK-7777 rework).
EDIT_LEFT_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) (?P<body>.*edits left in .*)$")
WARN_ISSUE_RE = re.compile(r"\bWARN: (\S+?):")
# The nearest 🥊 line above a refusal names the check that refused it. A
# "lefthook ... hook:" line starts a hook; it is not the failing check.
REFUSING_CHECK_RE = re.compile(r"🥊\s*([A-Za-z0-9_.-]+):")
HOLD_TABLE = HERE.parent / "hold-label-consumers.json"

OPEN_PRS_QUERY = """
query($o: String!, $n: String!) {
  repository(owner: $o, name: $n) {
    pullRequests(states: OPEN, first: 100, orderBy: {field: CREATED_AT, direction: ASC}) {
      nodes { number createdAt headRefName mergeable isDraft
              commits(last: 1) { nodes { commit { committedDate } } } }
    }
  }
}
"""

ISSUES_QUERY = """
query($t: String!, $a: String) {
  issues(first: 100, after: $a, filter: {
    team: {key: {eq: $t}},
    or: [
      {state: {type: {eq: "started"}}},
      {and: [{labels: {some: {name: {eq: "needs-triage"}}}},
             {state: {type: {in: ["backlog", "unstarted", "started", "triage"]}}}]}
    ]
  }) {
     nodes { id identifier createdAt startedAt dueDate description
              state { name type } labels { nodes { id name } }
              history(first: 100) { nodes { createdAt addedLabelIds } }
              comments(first: 100) {
                nodes { body createdAt }
                pageInfo { hasNextPage endCursor }
              } }
    pageInfo { hasNextPage endCursor }
  }
}
"""

# The next page of one issue's comment connection. The first page rides on
# ISSUES_QUERY; this query exists only for a thread longer than 100 comments.
COMMENTS_QUERY = """
query($id: String!, $a: String) {
  issue(id: $id) {
    comments(first: 100, after: $a) {
      nodes { body createdAt }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""


def _now() -> datetime:
    fixed = os.environ.get("KIPI_STALL_CHECK_NOW")
    return _ts(fixed) if fixed else datetime.now(timezone.utc)


def _ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def state_dir() -> pathlib.Path:
    return pathlib.Path(os.environ.get("KIPI_STALL_CHECK_STATE")
                        or pathlib.Path.home() / ".local" / "state" / "kipi" / "stall-check")


def p85(hours: list) -> float | None:
    """Nearest-rank p85. None below MIN_SAMPLE: two PRs are an anecdote, not a pace."""
    if len(hours) < MIN_SAMPLE:
        return None
    ordered = sorted(hours)
    return ordered[max(0, math.ceil(0.85 * len(ordered)) - 1)]


def cycle_hours(merged: list) -> list:
    return [(_ts(p["mergedAt"]) - _ts(p["createdAt"])).total_seconds() / 3600
            for p in merged if p.get("mergedAt") and p.get("createdAt")]


# ---------------------------------------------------------------------------
# the action ledger: one writer (cmd_record), append-only
# ---------------------------------------------------------------------------

def read_actions() -> dict:
    """{item: newest action row}. A torn line is skipped: one bad append must not
    hide every other recorded action and turn the whole board red."""
    path = state_dir() / "actions.jsonl"
    out = {}
    if not path.is_file():
        return out
    for line in path.read_text().splitlines():
        try:
            row = json.loads(line)
            at = _ts(row["at"])
        except (ValueError, KeyError, TypeError):
            continue
        prev = out.get(row.get("item"))
        if prev is None or at >= _ts(prev["at"]):
            out[row.get("item")] = row
    return out


def cmd_record(args) -> int:
    for field in ("item", "consumer", "action"):
        if not (getattr(args, field) or "").strip():
            print(f"stall-check record: --{field} is required", file=sys.stderr)
            return EXIT_USAGE
    d = state_dir()
    d.mkdir(parents=True, exist_ok=True)
    row = {"item": args.item.strip(), "consumer": args.consumer.strip(),
           "action": args.action.strip(), "at": _now().strftime("%Y-%m-%dT%H:%M:%SZ")}
    with (d / "actions.jsonl").open("a") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
    print(f"recorded {row['item']}: {row['consumer']}: {row['action']}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# reads: network or fixture, one shape
# ---------------------------------------------------------------------------

def _slug(repo: str) -> str:
    return repo.replace("/", "__")


def _gh_json(argv: list) -> list:
    proc = subprocess.run(["gh", *argv], capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(argv[:3])}: {proc.stderr.strip()[:200]}")
    return json.loads(proc.stdout)


def read_repo(repo: str, fixture: pathlib.Path | None) -> tuple:
    if fixture:
        merged = json.loads((fixture / f"{_slug(repo)}.merged.json").read_text())
        opened = json.loads((fixture / f"{_slug(repo)}.open.json").read_text())
        return merged, opened
    merged = _gh_json(["pr", "list", "-R", repo, "--state", "merged", "-L", str(MERGED_SAMPLE),
                       "--json", "number,createdAt,mergedAt"])
    # GraphQL, not `gh pr list --json commits`: that field pulls every commit and
    # every author, and on 2026-12-11 GitHub refused it for both repos (node limit
    # 1,000,000). Only the newest commit is read here, so only it is asked for.
    owner, name = repo.split("/", 1)
    data = _gh_json(["api", "graphql", "-f", f"query={OPEN_PRS_QUERY}",
                     "-F", f"o={owner}", "-F", f"n={name}"])
    nodes = data["data"]["repository"]["pullRequests"]["nodes"]
    opened = [{"number": p["number"], "createdAt": p["createdAt"],
               "headRefName": p["headRefName"], "mergeable": p["mergeable"],
               "isDraft": p["isDraft"],
               "commits": [{"committedDate": c["commit"]["committedDate"]}
                           for c in p["commits"]["nodes"]]} for p in nodes]
    return merged, opened


def _load_sync():
    spec = importlib.util.spec_from_file_location("linear_sync_for_stall_check",
                                                  HERE / "linear-sync.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _paged_comments(sync, issue: dict) -> list:
    """Every comment on an issue: the page already read plus its later pages.

    `comments(first: 100)` is only the first page. A park is the ticket's own
    state, and 100 later comments can push it off that page; a healthy probe
    then reads as no probe and stalls every run. The cursor is followed until
    the connection ends, with the same missing/looping cursor guards as
    capability_block_expiry._park_comments.
    """
    conn = issue.get("comments") or {}
    nodes = list(conn.get("nodes") or [])
    info = conn.get("pageInfo") or {}
    ident = issue.get("id") or issue.get("identifier")
    seen = set()
    while ident and info.get("hasNextPage"):
        cursor = info.get("endCursor")
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
        page = ((sync.graphql(COMMENTS_QUERY, {"id": ident, "a": cursor})
                 .get("issue") or {}).get("comments") or {})
        nodes.extend(page.get("nodes") or [])
        info = page.get("pageInfo") or {}
    return nodes


def read_issues(fixture: pathlib.Path | None) -> list:
    if fixture:
        return json.loads((fixture / "linear.issues.json").read_text())
    sync, nodes, after = _load_sync(), [], None
    while True:
        page = sync.graphql(ISSUES_QUERY, {"t": TEAM_KEY, "a": after})["issues"]
        for issue in page["nodes"]:
            issue["comments"] = {"nodes": _paged_comments(sync, issue)}
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return nodes
        after = page["pageInfo"]["endCursor"]


def worker_log_for(fixture: pathlib.Path | None) -> pathlib.Path | None:
    """The worker log under a fixture, or the live one. A fixture without a
    captured log reads no log at all: a test must never read the founder's."""
    if fixture:
        path = fixture / CONSUMER_LOG_NAME
        return path if path.is_file() else None
    explicit = os.environ.get("KIPI_STALL_CHECK_WORKER_LOG")
    if explicit:
        return pathlib.Path(explicit)
    state = os.environ.get("KIPI_STATE_DIR")
    base = pathlib.Path(state) if state else pathlib.Path.home() / ".config" / "kipi"
    return base / CONSUMER_LOG_NAME


def read_worker_outcomes(path: pathlib.Path | None, now: datetime) -> dict:
    """run-result and commit-refusal rows in the last CONSUMER_WINDOW_H hours.

    The worker logs through tee, so one logical row usually appears twice; both
    copies count, the same way the incident's 286-of-348 count was made. A
    refusal names its check on the nearest 🥊 line above it, as cap-ladder reads
    the same log; a repeated WARN for one commit reuses that check.
    """
    out = {"runs": 0, "pr_none": 0, "refusals": 0, "checks": {}}
    if not path:
        return out
    try:
        # One line in memory at a time: read whole, a 191 MB log peaked at 1.9 GB and
        # pushed the Mac into swap (ASK-7562). open() runs here, so a missing file raises here.
        lines = (l for raw in open(path, errors="replace") for l in raw.splitlines())
    except OSError:
        return out
    cutoff = now - timedelta(hours=CONSUMER_WINDOW_H)
    latest = now + timedelta(minutes=5)
    pending, seen, refused = "", {}, {}
    for line in lines:
        check = REFUSING_CHECK_RE.search(line)
        if check:
            name = check.group(1)
            pending = "" if name == "lefthook" else name
            continue
        run = RUN_RESULT_RE.match(line)
        if run:
            try:
                at = _ts(run.group("ts"))
            except ValueError:
                continue
            if cutoff <= at <= latest:
                out["runs"] += 1
                if run.group("pr") == "none":
                    out["pr_none"] += 1
            continue
        final = REFUSED_FINAL_RE.match(line)
        if final:
            try:
                in_window = cutoff <= _ts(final.group("ts")) <= latest
            except ValueError:
                in_window = False
            # The LAST check named refused the rework pass; tickets, not lines,
            # because tee writes each line twice.
            named = REFUSED_BY_RE.findall(final.group("why")) if in_window else []
            for name in (named[-1].strip(",").split(",") if named else []):
                refused.setdefault(name, set()).add(final.group("issue"))
        refusal = EDIT_LEFT_RE.match(line)
        if not refusal:
            continue
        try:
            at = _ts(refusal.group("ts"))
        except ValueError:
            continue
        body = refusal.group("body")
        found = WARN_ISSUE_RE.search(body) or re.search(
            r"\b([A-Z][A-Z0-9]*-\d+)\b", body)
        key = (refusal.group("ts"), found.group(1) if found else body)
        if key in seen:
            name = seen[key]
        else:
            name = pending
            seen[key] = name
            pending = ""
        if cutoff <= at <= latest:
            out["refusals"] += 1
            if name:
                out["checks"][name] = out["checks"].get(name, 0) + 1
    if refused:
        out["refused"] = {name: len(tickets) for name, tickets in refused.items()}
    return out


def consumer_failure(outcome: dict) -> dict | None:
    """One failing consumer shape, or None. Pure, so the thresholds are tested.

    Two independent signals: most runs produced no PR, or one refusing check
    accounts for most "edits left in" lines. The refusal majority names the
    reason when it fired; otherwise the reason is pr=none itself.
    """
    runs = outcome["runs"]
    refusals = outcome["refusals"]
    counts = outcome["checks"]
    top, top_n = "", 0
    for name in sorted(counts):
        if counts[name] > top_n:
            top, top_n = name, counts[name]
    ratio_bad = runs >= CONSUMER_MIN_RUNS and outcome["pr_none"] * 2 > runs
    majority_bad = bool(top) and top_n * 2 > refusals
    refused = outcome.get("refused", {})
    by = max(sorted(refused), key=refused.get, default="")
    if by and refused[by] >= CONSUMER_MIN_REFUSED and not majority_bad:
        return {"reason": by, "reason_count": refused[by], "refused": refused[by],
                "runs": runs, "pr_none": outcome["pr_none"],
                "refusals": refusals, "refusal_count": top_n}
    if not (ratio_bad or majority_bad):
        return None
    reason, reason_count = (top, top_n) if majority_bad else ("pr=none", outcome["pr_none"])
    return {"reason": reason, "reason_count": reason_count,
            "runs": runs, "pr_none": outcome["pr_none"],
            "refusals": refusals, "refusal_count": top_n}


def consumer_detail(failure: dict) -> str:
    if failure["reason"] == "pr=none":
        return f"{failure['pr_none']} of {failure['runs']} runs ended pr=none"
    if failure.get("refused"):
        return f"{failure['refused']} tickets had their commit refused for good by {failure['reason']}"
    return (f"{failure['refusal_count']} of {failure['refusals']} edits-left-in "
            f"lines name {failure['reason']}")


def consumer_line(failure: dict) -> str:
    return (f"CONSUMER-FAILING consumer={CONSUMER_STARTED}: "
            f"reason={failure['reason']} count={failure['reason_count']}. "
            f"{consumer_detail(failure)} in the last {CONSUMER_WINDOW_H}h")


def consumer_message(failure: dict) -> str:
    """The stable alert shape: counts vary, the reason does not, and
    alert-to-linear drops digits from the fingerprint."""
    return (f"CRITICAL stall-check (ASK-7556): consumer {CONSUMER_STARTED} is failing. "
            f"reason={failure['reason']} count={failure['reason_count']} in the last "
            f"{CONSUMER_WINDOW_H}h. {consumer_detail(failure)}. "
            f"run-result rows={failure['runs']}, pr=none={failure['pr_none']}, "
            f"edits-left-in={failure['refusals']}")


def slim_pr(p: dict) -> dict:
    """What the check reads of a PR, and all a fixture keeps: no title, no author."""
    dates = [c.get("committedDate") for c in p.get("commits") or [] if c.get("committedDate")]
    return {"number": p["number"], "createdAt": p["createdAt"],
            "headRefName": p.get("headRefName", ""), "mergeable": p.get("mergeable", ""),
            "isDraft": bool(p.get("isDraft")),
            "commits": [{"committedDate": max(dates)}] if dates else []}


def _probe_kind(probe) -> str:
    """The allowlisted kind of a probe spec, or "" when malformed.

    A fixture may keep the kind and never the value: `path:` and `write:` values
    are arbitrary absolute paths and can name clients. A bare kind is accepted
    so an already-slim fixture can be slimmed again without losing the wait.
    """
    kind, sep, value = str(probe or "").strip().partition(":")
    kind = kind.strip().lower()
    if kind not in PROBE_RULES.PROBES:
        return ""
    if sep and not value.strip():
        return ""
    return kind


def slim_issue(i: dict) -> dict:
    """A fixture keeps the alert marker and the current sanitized probe.

    It never keeps the description, comment bodies, or a probe value (client
    names): only the allowlisted probe kind survives a --dump-raw capture.
    """
    alert = is_alert(i)
    probe = current_park_probe(i) or str(i.get("capability_probe") or "")
    return {"identifier": i["identifier"], "createdAt": i["createdAt"],
            "startedAt": i.get("startedAt"), "dueDate": i.get("dueDate"),
            "description": f"<!-- {ALERT_MARKER}: x -->" if alert else "",
            "state": i.get("state") or {}, "labels": i.get("labels") or {"nodes": []},
            # --dump-raw writes this, so a fixture read back through slim_issue
            # must keep it: an already-slim issue has no comment to parse.
            "capability_probe": _probe_kind(probe),
            "capability_parked_at": current_park_started_at(i)
                                     or str(i.get("capability_parked_at") or "")}


# ---------------------------------------------------------------------------
# the decision, pure
# ---------------------------------------------------------------------------

def is_alert(issue: dict) -> bool:
    # Same structural form stall-sweep.is_alert and linear-worker.sh read.
    for chunk in (issue.get("description") or "").split("<!--")[1:]:
        if chunk.split("-->", 1)[0].split(":", 1)[0].strip() == ALERT_MARKER:
            return True
    return False


def labels_of(issue: dict) -> set:
    return {(n.get("name") or "") for n in ((issue.get("labels") or {}).get("nodes") or [])}


def load_hold_table(path: pathlib.Path = HOLD_TABLE):
    """hold-label-consumers.json "labels", the fleet's one table (ASK-4011). None
    when unreadable: the caller reports incomplete, never guesses a consumer."""
    try:
        rows = json.loads(path.read_text()).get("labels")
    except (OSError, ValueError, AttributeError):
        return None
    return rows if isinstance(rows, dict) else None


def _row_consumer(label: str, row: dict) -> tuple:
    cons, missing = row.get("consumer") or {}, row.get("missing") or {}
    if cons.get("path"):
        job = cons.get("job") or ""
        return (f"{pathlib.Path(cons['path']).name} ({job})" if job
                else pathlib.Path(cons["path"]).name), JOB_CADENCE_H.get(job, 0)
    outside = row.get("outside_consumer") or {}
    if outside.get("path"):
        job = outside.get("job") or ""
        name = f"{outside.get('repo') or ''} {outside['path']}".strip()
        return (f"{name} ({job})" if job else name), JOB_CADENCE_H.get(job, 0)
    # A row with no consumer is a known gap with its own ticket: no floor, it is
    # stalled from the bar on, and the line names the ticket that builds the mover.
    return f"none: {label} has no consumer ({missing.get('ticket') or 'no ticket'})", 0


def ticket_consumer(issue: dict, table: dict, since: datetime) -> tuple:
    """(consumer, floor hours) in the order the fleet's readers apply.

    ORDER (PR #1091 review r1, major 2): the first cut asked the state first, so an
    In Progress alert named the dispatch worker, whose ready() refuses every alert,
    and lost the alert lane's 24h floor. Same mistake stall-sweep fixed in PR #689.
      1. icebox: parked on purpose until its due date. Not stalled before it.
      2. alert: ready() refuses it before reading a label; only the alert lane moves it.
      3. hold-label-consumers.json, in file order: the label ready() refuses and the
         code that clears it, or the ticket that builds that code.
      4. otherwise the dispatch worker.
    """
    labels = labels_of(issue)
    if ICEBOX_LABEL in labels:
        due = issue.get("dueDate")
        until = (_ts(f"{due}T23:59:59Z") if due else since + timedelta(days=ICEBOX_DAYS))
        return CONSUMER_ICEBOX, max(0.0, (until - since).total_seconds() / 3600)
    if is_alert(issue):
        return CONSUMER_ALERT, JOB_CADENCE_H["com.kipi.linear-alert-triage"]
    if table is None:
        # Unreadable table: say so on the line, never fall through to the worker
        # (PR #1091 review r2, minor). cmd_run also reports the run incomplete.
        return CONSUMER_UNRESOLVED, 0
    owners = {l for l in labels if l.lower().startswith("owner:")}
    for label, row in table.items():
        if label.startswith("_") or not isinstance(row, dict):
            continue
        present = label in labels
        if row.get("refused_when") == "absent":
            # The owner sweep labels only a ticket with NO owner; another owner's
            # ticket is that owner's row, further down.
            if present or owners:
                continue
        elif not present:
            continue
        return _row_consumer(label, row)
    return CONSUMER_STARTED, JOB_CADENCE_H["com.kipi.dispatch"]


def newest_commit(pr: dict):
    dates = [_ts(c["committedDate"]) for c in pr.get("commits") or [] if c.get("committedDate")]
    return max(dates) if dates else None


#: lane_marker's live answer starts with this; stall-sweep.py splits on the same.
LANE_LIVE_PREFIX = "lane marker: "


def lane_holder():
    """linear-sync.lane_marker as a one-argument callable, or None if it cannot load.

    THE ONE LIVENESS RULE for an interactive lane, reused, not re-implemented:
    the worker's WIP release already reads it, and a second copy is how the two
    would disagree. ONLY A LIVE ANSWER COUNTS HERE (PR #1103 review r1, minor 1):
    lane_marker also returns a reason for a torn or expiry-less marker, which the
    worker reads as "hold" but stall-sweep.lane_classes reads as a gap. Counting
    it as a consumer action would silence this check for that ticket for good.
    """
    try:
        sync = _load_sync()
    except Exception:  # noqa: BLE001 - no lane reader is no hold, never a crash
        return None
    def live(ident, now=None):
        why = sync.lane_marker(ident, now)
        return why if why.startswith(LANE_LIVE_PREFIX) else ""
    return live


def current_park_started_at(issue: dict) -> str:
    """When the current blocked:capability label was added, or "".

    The producer scopes a probe to this same history edge before it trusts a
    marker. Without the label id or a matching history row, a marker cannot be
    attributed to the current park and stays untrusted.
    """
    labels = (issue.get("labels") or {}).get("nodes") or []
    wanted = {n.get("id") for n in labels
              if n.get("name") == PROBE_RULES.BLOCK_LABEL and n.get("id")}
    if not wanted:
        return ""
    rows = (issue.get("history") or {}).get("nodes") or []
    stamps = [str((n or {}).get("createdAt") or "") for n in rows
              if wanted.intersection((n or {}).get("addedLabelIds") or [])]
    return max(stamps, default="")


def capability_park_started_at(issue: dict) -> str:
    """When the CURRENT blocked:capability label was added, or "".

    A slim issue keeps only `capability_parked_at`; a raw one resolves it from
    Linear history. Unknown is not zero: decide() falls back to the ticket age.
    """
    if "capability_parked_at" in issue:
        return str(issue.get("capability_parked_at") or "")
    return current_park_started_at(issue)


def current_park_probe(issue: dict) -> str:
    """The newest capability park's runnable probe, sanitized, or "".

    A slim issue keeps this field and never the comment bodies: a park comment
    can name clients, while this check only needs the allowlisted marker. The
    newest park is the current one; an older park's probe must not quiet a
    re-park that recorded none.
    """
    since = current_park_started_at(issue)
    if not since:
        return ""
    nodes = (issue.get("comments") or {}).get("nodes") or []
    # The park comment is best-effort. A re-park whose comment was lost still
    # has the previous park's marker in its thread, so only comments created
    # at or after the current label addition are evidence for this park.
    nodes = [n for n in nodes if str((n or {}).get("createdAt") or "") >= since]
    # Linear may serve the connection newest-first; order by createdAt so the
    # index breaks a same-timestamp tie toward the newer park either way.
    nodes = sorted(nodes, key=lambda n: str((n or {}).get("createdAt") or ""))
    parks = []
    for index, node in enumerate(nodes):
        body = (node or {}).get("body") or ""
        matches = list(PROBE_RULES.PROBE_MARKER.finditer(body))
        if "blocked on a missing capability" not in body.lower() and not matches:
            continue
        parks.append((str((node or {}).get("createdAt") or ""), index, matches))
    if not parks:
        return ""
    matches = max(parks, key=lambda row: (row[0], row[1]))[2]
    if not matches:
        return ""
    probe = matches[-1].group(1).strip()
    kind, sep, value = probe.partition(":")
    if not (sep and kind.strip().lower() in PROBE_RULES.PROBES and value.strip()):
        return ""
    return probe


def probe_waiting(issue: dict) -> bool:
    """True when the CURRENT capability park recorded a runnable probe.

    A block whose probe still fails is waiting on the outside capability, exactly
    like a credential block waits on its open founder ask. capability_block_expiry.py
    is acting on it every 6h, so a stall line would name a healthy consumer.

    The current park is the newest park comment, not the newest marker anywhere:
    a re-park can have no probe, and an old marker must not quiet it. Comments are
    sorted by createdAt because Linear may serve the connection newest-first.
    Missing comments or a malformed marker is False: the 12h floor still speaks.
    A slim issue carries only the sanitized `capability_probe` field; a raw one
    is read through current_park_probe().
    """
    if "capability_probe" in issue:
        return bool(_probe_kind(issue.get("capability_probe")))
    return bool(_probe_kind(current_park_probe(issue)))


def open_asks() -> set:
    """Tickets with a founder ask still open, from cap-ladder.py's ask file.

    A credential block keeps blocked:capability until its ask is answered, so the ask is
    the consumer and the job that filed it is not stalled (PR #1489 round 3). Unreadable
    or absent is no ask: this check then speaks, it never goes quiet on a bad read."""
    path = pathlib.Path(os.environ.get("CAP_LADDER_STATUS")
                        or pathlib.Path.home() / ".local/state/kipi/morning-status.jsonl")
    out = set()
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("issue") and not row.get("resolved"):
            out.add(row["issue"])
    return out


def decide(repos: dict, issues: list, actions: dict, now: datetime,
           table: dict | None = None, lane=None, asks: set | None = None) -> tuple:
    """(stalled rows, bars). repos: {repo: (merged, open)}. Pure apart from
    `lane`, an optional ident -> reason callable (lane_holder()); "" means no
    live lane."""
    bars, pooled = {}, []
    for repo, (merged, _) in repos.items():
        hrs = cycle_hours(merged)
        pooled += hrs
        bars[repo] = p85(hrs)
    bars["pooled"] = p85(pooled)
    stalled = []

    def fresh_action(item: str, bar: float):
        row = actions.get(item)
        if row and now - _ts(row["at"]) <= timedelta(hours=max(bar, 2 * RUN_INTERVAL_H)):
            return row
        return None

    branch_commit = {}
    for repo, (_, opened) in repos.items():
        bar = bars[repo]
        for pr in opened:
            head = (pr.get("headRefName") or "").lower()
            for m in re.finditer(r"ask-(\d+)", head):
                c = newest_commit(pr)
                key = f"ASK-{m.group(1)}"
                if c and (key not in branch_commit or c > branch_commit[key]):
                    branch_commit[key] = c
            if bar is None:
                continue
            age = (now - _ts(pr["createdAt"])).total_seconds() / 3600
            if age <= bar:
                continue
            item = f"{repo}#{pr['number']}"
            c = newest_commit(pr)
            if c and (now - c).total_seconds() / 3600 <= bar:
                continue
            if fresh_action(item, bar):
                continue
            consumer = CONSUMER_PR if age >= PR_OWNER_AGE_H else CONSUMER_PR_YOUNG
            stalled.append({"item": item, "kind": "pr", "age_h": round(age, 1),
                            "bar_h": round(bar, 1), "consumer": consumer,
                            "note": f"{pr.get('mergeable', '')} branch "
                                    f"{pr.get('headRefName') or '?'}"})
    pooled_bar = bars["pooled"]
    if pooled_bar is not None:
        for issue in issues:
            ident = issue["identifier"]
            started = (issue.get("state") or {}).get("type") == "started"
            since = issue.get("startedAt") if started and issue.get("startedAt") \
                else issue["createdAt"]
            # A CAPABILITY PARK HAS ITS OWN CLOCK (codex review, PR #1666).
            # The 12h floor is how long the capability consumer may take from
            # the park, not from a ticket that can be years old. A block parked
            # minutes ago is not stalled because its ticket is.
            if "blocked:capability" in labels_of(issue):
                parked = capability_park_started_at(issue)
                try:
                    if parked and _ts(parked) > _ts(since):
                        since = parked
                except ValueError:
                    pass
            age = (now - _ts(since)).total_seconds() / 3600
            consumer, floor = ticket_consumer(issue, table, _ts(since))
            bar = max(pooled_bar, floor)
            if age <= bar:
                continue
            c = branch_commit.get(ident)
            if c and (now - c).total_seconds() / 3600 <= bar:
                continue
            if fresh_action(ident, bar):
                continue
            # A LIVE LANE MARKER IS A CONSUMER ACTION (ASK-6889). 2026-12-11 three
            # interactive runs (ASK-6867, ASK-6828, ASK-6013) read stalled past
            # the 1.6h p85: an interactive session makes no PR commit and records
            # no row until it pushes, and the marker is the only sign it is there.
            if lane and lane(ident, now):
                continue
            # A CAPABILITY BLOCK WAITS ON SOMETHING OUTSIDE (PR #1489 round 3). A
            # credential waits on its open founder ask; a block with a recorded
            # probe waits on the capability the 6h job re-tests. Neither is a
            # stalled consumer. A block with no probe, or a malformed one, keeps
            # the 12h floor so a route that never landed still speaks.
            if ident in (asks or ()) and "blocked:capability" in labels_of(issue):
                continue
            if probe_waiting(issue) and "blocked:capability" in labels_of(issue):
                continue
            kind = "in-progress" if started else TRIAGE_LABEL
            stalled.append({"item": ident, "kind": kind, "age_h": round(age, 1),
                            "bar_h": round(bar, 1), "consumer": consumer, "note": ""})
    return stalled, bars


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------

def _critical_stall():
    """critical-stall-alarm.py, the one escalation path (ASK-7757)."""
    spec = importlib.util.spec_from_file_location("critical_stall_for_stall_check",
                                                  HERE / "critical-stall-alarm.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def escalate_repeat(msg: str, who: str):
    """None when this finding has no open ticket yet (file it). Otherwise the
    escalation outcome, and the caller files nothing.

    THE SCAR (ASK-7757, RCA reason W2): this job sent the same consumer's line every
    4h and alert-to-linear answered "repeat #N (counted)" 246 times. ASK-6900 reached
    repeat #55 while its consumer stayed broken. The second sighting of an open
    finding now puts its ticket on the critical list once, through critical-stall's
    escalate(): ranked first by the worker, watched hourly, raised to Urgent if it
    still does not move. A third sighting prints one line and files nothing.
    """
    cs = _critical_stall()
    ticket = cs.open_alert(msg, "stall-check")
    if not ticket:
        return None
    got = cs.escalate(ticket, "critical", "stall-check",
                      f"stall-check saw the same finding again while {ticket} was open: "
                      f"consumer {who}")
    if got == "failed":
        # The escalation could not be written: say so, and still file nothing new.
        # Filing would only add a repeat count to the ticket we just failed to raise.
        print(f"  ESCALATION FAILED {ticket} ({who}); retried next run", file=sys.stderr)
    else:
        print(f"  ESCALATED {ticket} to the critical list ({who})" if got == "escalated"
              else f"  HELD {ticket}: escalated earlier, still open ({who})")
    return got


def notify(stalled: list) -> int:
    """One line per consumer through the fleet alert path. Returns failures."""
    by = {}
    for row in stalled:
        by.setdefault(row["consumer"], []).append(row)
    failed = 0
    env = dict(os.environ, KIPI_NOTIFY_LABEL="stall-check")
    for consumer, rows in sorted(by.items()):
        # ONE LINE PER CONSUMER MUST BE ONE TICKET. alert-to-linear.fingerprint keeps
        # word tokens and drops digits, "(+N more)" and every path-shaped token. Ids
        # joined with ", " left one "ask" word per id, so a group of 6 and of 7 were
        # two tickets (PR #1091 review r1, major 3). Joined with "/" and ended with
        # "/", the whole list is one path-shaped token at any size. The test pins
        # this against the real fingerprint(), so a rule change there fails here.
        ids = "/".join(r["item"] for r in rows[:15]) + "/"
        if len(rows) > 15:
            ids += f" (+{len(rows) - 15} more)"
        msg = (f"stall-check (ASK-3816): {len(rows)} item(s) older than p85 with no consumer "
               f"action. Consumer: {consumer}. Items: {ids}. Full list: stall-check.out.log. "
               f"Record an action with "
               f"stall-check.py record, or file the missing consumer.")
        got = escalate_repeat(msg, consumer)
        if got is not None:
            failed += got == "failed"
            continue
        rc = subprocess.run(["bash", str(HERE / "slack-notify.sh"), msg], env=env).returncode
        # Only 0 is filed. 3 (no Linear key) files nothing, and with --apply exiting
        # 0 on "filed", reading 3 as success would drop the list silently.
        if rc != 0:
            failed += 1
            print(f"  notify FAILED rc {rc} for {consumer}", file=sys.stderr)
    return failed


def notify_consumer(failure: dict) -> int:
    """One critical line for the failing consumer. Returns 1 when unfiled."""
    env = dict(os.environ, KIPI_NOTIFY_LABEL="stall-check")
    msg = consumer_message(failure)
    got = escalate_repeat(msg, CONSUMER_STARTED)
    if got is not None:
        return int(got == "failed")
    rc = subprocess.run(["bash", str(HERE / "slack-notify.sh"), msg], env=env).returncode
    if rc != 0:
        print(f"  notify FAILED rc {rc} for consumer outcome", file=sys.stderr)
        return 1
    return 0


def cmd_run(args) -> int:
    fixture = pathlib.Path(args.fixture) if args.fixture else None
    if args.apply and (fixture or os.environ.get("PYTEST_CURRENT_TEST")):
        print("stall-check: --apply refused under a fixture or pytest", file=sys.stderr)
        return EXIT_USAGE
    repos, incomplete = {}, []
    for repo in args.repo or DEFAULT_REPOS:
        try:
            merged, opened = read_repo(repo, fixture)
        except Exception as exc:  # noqa: BLE001 - one repo must not hide the others
            incomplete.append(f"{repo}: {str(exc)[:160]}")
            continue
        repos[repo] = (merged, [slim_pr(p) for p in opened])
    try:
        issues = [slim_issue(i) for i in read_issues(fixture)]
    except Exception as exc:  # noqa: BLE001
        incomplete.append(f"linear: {str(exc)[:160]}")
        issues = []
    if args.dump_raw:
        out = pathlib.Path(args.dump_raw)
        out.mkdir(parents=True, exist_ok=True)
        for repo, (merged, opened) in repos.items():
            (out / f"{_slug(repo)}.merged.json").write_text(json.dumps(merged, indent=1))
            (out / f"{_slug(repo)}.open.json").write_text(json.dumps(opened, indent=1))
        (out / "linear.issues.json").write_text(json.dumps(issues, indent=1))
    table = load_hold_table()
    if table is None:
        incomplete.append(f"{HOLD_TABLE.name}: unreadable, ticket consumers not resolved")
    now = _now()
    stalled, bars = decide(repos, issues, read_actions(), now, table,
                           lane=lane_holder(), asks=open_asks() if not args.fixture else set())
    failure = consumer_failure(read_worker_outcomes(worker_log_for(fixture), now))
    for repo, bar in bars.items():
        if bar is None:
            incomplete.append(f"{repo}: fewer than {MIN_SAMPLE} merged PRs, no p85")
        else:
            print(f"p85 {repo}: {bar:.1f}h")
    if failure:
        print(consumer_line(failure))
    for row in stalled:
        print(f"STALLED {row['kind']} {row['item']} age {row['age_h']}h > p85 "
              f"{row['bar_h']}h, no consumer action. consumer: {row['consumer']}"
              + (f" [{row['note']}]" if row["note"] else ""))
    for line in incomplete:
        print(f"INCOMPLETE {line}", file=sys.stderr)
    print(f"stall-check: {len(stalled)} stalled, {len(incomplete)} incomplete read(s)")
    if args.apply and failure and notify_consumer(failure):
        incomplete.append("notify")
    if args.apply and stalled and notify(stalled):
        incomplete.append("notify")
    if incomplete:
        return EXIT_INCOMPLETE
    # Filed is handed. launchd-health-check and fleet-health-daily read a non-zero
    # LastExitStatus as a failing job and file their own ticket every run; stalled
    # items are this job's steady state, so exit 1 under --apply made a working job
    # look broken and hid a real crash in the noise (PR #1091 review r1, major 1).
    # stall-sweep.py exits the same way.
    if (stalled or failure) and not args.apply:
        return EXIT_RED
    return EXIT_OK


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd")
    run = sub.add_parser("run", help="measure p85 and list stalled items")
    run.add_argument("--repo", action="append", help="owner/name; repeatable")
    run.add_argument("--apply", action="store_true", help="file through slack-notify.sh")
    run.add_argument("--fixture", help="read captured JSON from this dir")
    run.add_argument("--dump-raw", help="write the slimmed reads here (fixture capture)")
    rec = sub.add_parser("record", help="record a consumer action on an item")
    rec.add_argument("--item", required=True, help="owner/repo#N or ASK-N")
    rec.add_argument("--consumer", required=True)
    rec.add_argument("--action", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "record":
        return cmd_record(args)
    ap.print_usage(sys.stderr)
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())