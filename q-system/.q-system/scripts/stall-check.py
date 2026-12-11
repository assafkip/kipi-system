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

EXIT
  0  nothing stalled
  1  at least one stalled item (each printed with its consumer)
  2  usage
  9  incomplete: a read failed or a repo has fewer than 3 merged PRs. What was
     read is still printed and still filed, never "could not look" read as clean.

--apply files ONE slack-notify.sh line per consumer, listing every item id
(alert-to-linear.py dedupes repeats into the open ticket). Without --apply it only
prints. --fixture DIR reads captured gh/Linear JSON instead of the network and
never files.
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
CONSUMER_STARTED = "linear-worker.sh via kipi-dispatch.sh (com.kipi.dispatch)"
CONSUMER_ALERT = "linear-alert-triage.py (com.kipi.linear-alert-triage)"
CONSUMER_UNOWNED = "linear-owner-sweep.py (com.kipi.linear-owner-sweep)"
# hold-label-consumers.json row owner:assaf: nothing moves it (ASK-3961).
CONSUMER_FOUNDER = "none: owner:assaf has no consumer (ASK-3961)"
# pr-owner.py AGE_S: a PR younger than 48h "belongs to whatever opened it". That
# window is where #845 sat CONFLICTING on 2026-12-11, so a PR in it names its opener.
PR_OWNER_AGE_H = 48
# A consumer cannot act faster than launchd runs it. Without this floor every alert
# reads stalled 2.2h after filing on a healthy night, and a check that is red by
# construction is ignored (measured 2026-12-11: 638 of 667 items were alerts).
# Hours, from each job's plist: alert triage 02:30 daily, owner sweep 02:00 daily.
CADENCE_H = {CONSUMER_ALERT: 24, CONSUMER_UNOWNED: 24}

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
    nodes { identifier createdAt startedAt description
            state { name type } labels { nodes { name } } }
    pageInfo { hasNextPage endCursor }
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


def read_issues(fixture: pathlib.Path | None) -> list:
    if fixture:
        return json.loads((fixture / "linear.issues.json").read_text())
    sync, nodes, after = _load_sync(), [], None
    while True:
        page = sync.graphql(ISSUES_QUERY, {"t": TEAM_KEY, "a": after})["issues"]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return nodes
        after = page["pageInfo"]["endCursor"]


def slim_pr(p: dict) -> dict:
    """What the check reads of a PR, and all a fixture keeps: no title, no author."""
    dates = [c.get("committedDate") for c in p.get("commits") or [] if c.get("committedDate")]
    return {"number": p["number"], "createdAt": p["createdAt"],
            "headRefName": p.get("headRefName", ""), "mergeable": p.get("mergeable", ""),
            "isDraft": bool(p.get("isDraft")),
            "commits": [{"committedDate": max(dates)}] if dates else []}


def slim_issue(i: dict) -> dict:
    """A fixture keeps the alert marker, never the description text (client names)."""
    alert = is_alert(i)
    return {"identifier": i["identifier"], "createdAt": i["createdAt"],
            "startedAt": i.get("startedAt"),
            "description": f"<!-- {ALERT_MARKER}: x -->" if alert else "",
            "state": i.get("state") or {}, "labels": i.get("labels") or {"nodes": []}}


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


def ticket_consumer(issue: dict) -> str:
    labels = labels_of(issue)
    if (issue.get("state") or {}).get("type") == "started":
        return CONSUMER_STARTED
    if is_alert(issue):
        return CONSUMER_ALERT
    if "owner:assaf" in labels:
        return CONSUMER_FOUNDER
    if "owner:sana" in labels:
        return CONSUMER_STARTED
    return CONSUMER_UNOWNED


def newest_commit(pr: dict):
    dates = [_ts(c["committedDate"]) for c in pr.get("commits") or [] if c.get("committedDate")]
    return max(dates) if dates else None


def decide(repos: dict, issues: list, actions: dict, now: datetime) -> tuple:
    """(stalled rows, bars). repos: {repo: (merged, open)}. Pure: no I/O."""
    bars, pooled = {}, []
    for repo, (merged, _) in repos.items():
        hrs = cycle_hours(merged)
        pooled += hrs
        bars[repo] = p85(hrs)
    bars["pooled"] = p85(pooled)
    stalled = []

    def fresh_action(item: str, bar: float):
        row = actions.get(item)
        if row and now - _ts(row["at"]) <= timedelta(hours=bar):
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
            consumer = CONSUMER_PR if age >= PR_OWNER_AGE_H else (
                f"its opener (branch {pr.get('headRefName') or '?'}); "
                f"{CONSUMER_PR} only takes it at {PR_OWNER_AGE_H}h")
            stalled.append({"item": item, "kind": "pr", "age_h": round(age, 1),
                            "bar_h": round(bar, 1), "consumer": consumer,
                            "note": pr.get("mergeable", "")})
    pooled_bar = bars["pooled"]
    if pooled_bar is not None:
        for issue in issues:
            ident = issue["identifier"]
            started = (issue.get("state") or {}).get("type") == "started"
            since = issue.get("startedAt") if started and issue.get("startedAt") \
                else issue["createdAt"]
            age = (now - _ts(since)).total_seconds() / 3600
            consumer = ticket_consumer(issue)
            bar = max(pooled_bar, CADENCE_H.get(consumer, 0))
            if age <= bar:
                continue
            c = branch_commit.get(ident)
            if c and (now - c).total_seconds() / 3600 <= bar:
                continue
            if fresh_action(ident, bar):
                continue
            kind = "in-progress" if started else TRIAGE_LABEL
            stalled.append({"item": ident, "kind": kind, "age_h": round(age, 1),
                            "bar_h": round(bar, 1), "consumer": consumer, "note": ""})
    return stalled, bars


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------

def notify(stalled: list) -> int:
    """One line per consumer through the fleet alert path. Returns failures."""
    by = {}
    for row in stalled:
        by.setdefault(row["consumer"], []).append(row)
    failed = 0
    env = dict(os.environ, KIPI_NOTIFY_LABEL="stall-check")
    for consumer, rows in sorted(by.items()):
        # 15 ids then "(+N more)": alert-to-linear.fingerprint drops digits and that
        # suffix, so a list that grows from 600 to 640 stays the same ticket. The
        # full list is on the job's stdout log; the line names where.
        ids = ", ".join(r["item"] for r in rows[:15])
        if len(rows) > 15:
            ids += f" (+{len(rows) - 15} more)"
        msg = (f"stall-check (ASK-3816): {len(rows)} item(s) older than p85 with no consumer "
               f"action. Consumer: {consumer}. Items: {ids}. Full list: stall-check.out.log. "
               f"Record an action with "
               f"stall-check.py record, or file the missing consumer.")
        rc = subprocess.run(["bash", str(HERE / "slack-notify.sh"), msg], env=env).returncode
        if rc not in (0, 3):
            failed += 1
            print(f"  notify FAILED rc {rc} for {consumer}", file=sys.stderr)
    return failed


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
    now = _now()
    stalled, bars = decide(repos, issues, read_actions(), now)
    for repo, bar in bars.items():
        if bar is None:
            incomplete.append(f"{repo}: fewer than {MIN_SAMPLE} merged PRs, no p85")
        else:
            print(f"p85 {repo}: {bar:.1f}h")
    for row in stalled:
        print(f"STALLED {row['kind']} {row['item']} age {row['age_h']}h > p85 "
              f"{row['bar_h']}h, no consumer action. consumer: {row['consumer']}"
              + (f" [{row['note']}]" if row["note"] else ""))
    for line in incomplete:
        print(f"INCOMPLETE {line}", file=sys.stderr)
    print(f"stall-check: {len(stalled)} stalled, {len(incomplete)} incomplete read(s)")
    if args.apply and stalled and notify(stalled):
        incomplete.append("notify")
    if incomplete:
        return EXIT_INCOMPLETE
    return EXIT_RED if stalled else EXIT_OK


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
