#!/usr/bin/env python3
"""Daily outcome loop for merged work on main (ASK-7785; was the ASK-6627 one-off watch).

WHY A STANDING LOOP. The one-off 7-day watch on the pass 3 reviewer prompt (PR #1089)
closed 2026-12-17 with status "worse": CI red on main went from 2 in the week before
to 7 after. It filed ONE ticket at 3 vs 2 (ASK-7038), that ticket was canceled as
noise ("no minimum sample or cause attribution"), and the climb to 7 was never
looked at, because the watch only ever filed once per window and then printed
"window closed" every day. Lesson ASK-7694: judge a review process by real outcomes
over days. RCAs: rca-chief-and-queue-circling-2026-12-21 root cause 2 (nothing
measures the pipeline's output), rca-compounding-problems-umbrella-2026-12-20 root
cause 1 (Done means merged).

WHAT IT MEASURES, each day, for the last 7 days against the prior 28 days (the
baseline, scaled to a week):
  reverts       PRs reverted by a commit on main in the window, per 1,000 merges.
                Matched by merge-survival.py's find_reverts (no second matcher).
  fix_forwards  merged PRs that re-fix an earlier PR: they cite one of its ASK ids
                within --fix-days. merge-survival.py's find_refixes. An upper bound:
                a staged rollout cites one id across PRs. Reported, NOT alerted
                (see ALERTING for the measurement behind that).
  ci_red        failed push runs on main. Each red run is ATTRIBUTED to the first red
                commit of its streak (per workflow, the head sha of the first failing
                run after a green one), the way ASK-7038's triage bisected. A run
                whose first red commit is labelled in review-outcome-labels.json as
                flaky or environment is listed and NOT counted as reviewer output.
  rca_cites     RCA files under --rca-dir, dated in the window by their filename,
                that cite (#N or PR N) a PR merged on main in the RCA_RECENT days
                before the RCA. The recency bound is what keeps a chief RCA citing
                chief PR #694 from matching kipi-system #694 (measured on the live
                RCA folder 2026-12-21); a bare number names no repo.
  nightly_red   scheduled workflows on main (Nightly gates, Heartbeat) whose newest
                runs failed on NIGHTLY_MIN_NIGHTS or more days in a row. Not a
                baseline comparison: one red night is noise, two is a broken main
                nobody pushed. Alerted per workflow, once per ISO week (ASK-7794).

  readers       (ASK-7844) heads that two reviewers with tools read: how many had a
                blocker or major, and who named one: the first reader, the second or both.
                Per pair of makers, the last 7 days, from the two .work-rounds.jsonl
                ledgers and the review files. The order of the readers rests on seven
                heads of evidence so far; this adds to it every day.
                Also seats_down: the days each seat gave no review, from
                review-seats-health.log. Reported, never alerted: a login without
                credit is an outage, not work.

  trial         (ASK-3829) among trial-model reads, misses are reverts or non-excluded first red commits on main.
                It cannot see a fault nobody reverted and no main check caught, or a PR last read by another model.

WORSE = the window value is above the baseline AND the window has at least
MIN_SAMPLE events. The minimum sample is what ASK-7038's cancel asked for: 3 vs 2
is not a signal.

ON A MISS: one line per worse metric through alert-to-linear.py, at most once per
metric per ISO week (state: alerted[metric] = week). The alert text holds the
metric's words and only numbers and shas otherwise, so alert-to-linear's
fingerprint (it strips digits and shas) is one per metric: while that ticket is
open a weekly repeat lands on it as a comment; once it is closed or canceled the
next week's miss opens a NEW ticket. A sustained miss never goes silent after one
cancel, which is exactly what happened to ASK-7038.

STATE: <state>/review-outcome-watch.json (latest), .jsonl (one line per run), and
review-trial.json (the trial count). This script is the only writer of all three.

Exit: 0 healthy or filed; 1 a source could not be read or an alert did not file,
so com.kipi.launchd-health sees a broken loop instead of a quiet one.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ALERT_SCRIPT = HERE / "alert-to-linear.py"
LABELS_DEFAULT = HERE.parent / "review-outcome-labels.json"
WINDOW = timedelta(days=7)
BASELINE = timedelta(days=28)
MIN_SAMPLE = 3
NIGHTLY_MIN_NIGHTS = 2  # a scheduled workflow red this many days running is a miss (ASK-7794)
NIGHTLY_SPAN = timedelta(hours=20)  # a nightly cron drifts minutes, not hours
METRICS = ("reverts", "fix_forwards", "ci_red", "rca_cites")
# fix_forwards is measured and reported, never alerted. Replayed 2026-12-10..17:
# 50 re-fixes vs 11 a week, and 39 of the 50 were planned multi-PR tickets
# (ASK-7149 lanes, ASK-6627 rollout stages, ASK-7106, ASK-6247, ASK-7062). A metric
# that is "worse" every week on staged work files a ticket that gets canceled as
# noise, which is the exact way ASK-7038 died. It alerts once the matcher can tell
# a planned stage from a fix (merge-survival.py names the same upper bound).
ALERTING = ("reverts", "ci_red", "rca_cites")
EXCLUDED_CLASSES = ("flaky", "environment")
RCA_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\.md$")
RCA_RECENT = timedelta(days=14)
PR_CITE_RE = re.compile(r"(?:#|\bPR\s+)(\d{2,6})\b")
RUN_FIELDS = "conclusion,createdAt,workflowName,event,headSha,databaseId"


def _load_merge_survival():
    # One matcher for reverts and re-fixes (ASK-7785 DoR): import it, never copy it.
    spec = importlib.util.spec_from_file_location("merge_survival", HERE / "merge-survival.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MS = _load_merge_survival()


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def state_dir() -> Path:
    return Path(os.environ.get("KIPI_STATE_DIR") or Path.home() / ".local/state/kipi")


# ---- the readers (ASK-7844) ------------------------------------------------

REVIEW_AT_RE = re.compile(r"-(\d{8}-\d{6})\.md$")
SEVERITY_RE = re.compile(r"(blocker|major|minor|nit)\|")


def maker_of(text: str) -> str:
    return ("kimi" if text.startswith("bedrock_review:") else
            "codex" if "OpenAI Codex v" in text[:4000] else "claude")


def read_review(path: Path) -> tuple[str, bool]:
    """-> (who wrote this review, did it name a blocker or major). The answer is found the way
    findings_block() in pr-verdict-lib.sh finds it: the last block, not one left open, not the
    prompt's example, whose row has no real severity. Notes after it are the parser's own."""
    text = path.read_text(errors="replace")
    answer = rows = None
    for line in text.splitlines():
        if line.startswith("FINDINGS:"):
            rows = []
        elif rows is not None and line.startswith("END FINDINGS"):
            if not rows or any(SEVERITY_RE.match(r) for r in rows):
                answer = rows
            rows = None
        elif rows is not None and line.strip():
            rows.append(line)
    if answer is None or rows is not None:
        raise ValueError(f"no FINDINGS block in {path.name}")
    return maker_of(text), any(r.startswith(("blocker|", "major|")) for r in answer)


def readers(reviews: Path, start: datetime, end: datetime) -> dict:
    last: tuple[dict, dict] = ({}, {})
    for seen, folder in zip(last, (reviews, reviews / "codex")):
        for line in (folder / ".work-rounds.jsonl").read_text().splitlines():
            row = json.loads(line)
            at = REVIEW_AT_RE.search(row.get("review") or "")
            # `tools` is written since 2026-12-24; a row without it cannot say who could run code.
            if row.get("tools") is not True or not row.get("head") or not at:
                continue
            if start <= datetime.strptime(at.group(1), "%Y%m%d-%H%M%S").astimezone(timezone.utc) < end:
                seen[(row["slug"], row["pr"], row["head"])] = folder / row["review"]
    pairs: dict[str, dict[str, int]] = {}
    unread = 0
    for key in sorted(last[0].keys() & last[1].keys(), key=str):
        try:
            (first, one), (second, two) = read_review(last[0][key]), read_review(last[1][key])
        except (OSError, ValueError):
            unread += 1
            continue
        row = pairs.setdefault(f"{first} then {second}", {"heads": 0, "only_first": 0, "only_second": 0, "both": 0})
        row["heads"] += 1
        if one or two:
            row["both" if one and two else "only_first" if one else "only_second"] += 1
    down: dict[str, set] = {}
    # Codex is the first link for each first read, so a Claude read next to no failed seat was asked
    # for by name: KIPI_ROUTE_SEAT=claude stood in 10 briefs after its reason was gone (2026-12-24).
    forced = sorted({f"{key[0]}#{key[1]}" for key, path in last[0].items()
                     if path.exists() and not any(path.parent.glob(path.name + ".*-failed"))
                     and maker_of(path.read_text(errors="replace")) == "claude"})
    log = reviews.parent / "review-seats-health.log"
    for line in log.read_text(errors="replace").splitlines() if log.exists() else []:
        day, _, rest = line.partition(" ")
        if start.date().isoformat() < day <= end.date().isoformat():
            down.setdefault(rest.split(" ")[0], set()).add(day)
    return {"pairs": pairs, "unreadable": unread, "forced_to_claude": forced,
            "seats_down": {k: len(v) for k, v in sorted(down.items())}}


# ---- sources -------------------------------------------------------------

def load_runs(repo: str, since: datetime, runs_json: str | None, limit: int = 1000,
              event: str = "push") -> list[dict]:
    # One gh call per event, never one unfiltered call: on 2026-12-21 main had 806
    # push + 193 schedule runs in 48 days, so a shared --limit 1000 page would have
    # truncated the push baseline as soon as the scheduled runs were added to it.
    if runs_json:
        rows = json.loads(Path(runs_json).read_text())
    else:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            raise MS.SourceError("refused: live gh read under pytest (pass --runs-json)")
        rows = week_pages(since.date(), datetime.now(timezone.utc).date(),
                          lambda created: _run_page(repo, event, created, limit))
    return [r for r in rows if r.get("event") == event and r.get("createdAt")]


def week_pages(first, last, page) -> list[dict]:
    """Every run from day `first` to day `last`, asked for one week at a time.

    WHY (ASK-7886). GitHub returns at most 1000 runs for one filtered search. Main
    passed 1000 push runs in this loop's 42-day window on 2026-12-22, so the loop
    exited "nothing judged" each day and stopped counting red nightly runs."""
    seen, day = {}, first
    while day <= last:
        end = min(day + timedelta(days=6), last)
        for r in page(f"{day.isoformat()}..{end.isoformat()}"):
            seen[r["databaseId"]] = r
        day = end + timedelta(days=1)
    return list(seen.values())


def _run_page(repo: str, event: str, created: str, limit: int) -> list[dict]:
    out = subprocess.run(["gh", "run", "list", "--repo", repo, "--branch", "main", "--event", event,
                          "--created", created, "--limit", str(limit), "--json", RUN_FIELDS],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise MS.SourceError(f"gh run list rc={out.returncode}: {out.stderr.strip()[:300]}")
    rows = json.loads(out.stdout or "[]")
    # A full page means older runs were cut off and the baseline is short.
    if len(rows) >= limit:
        raise MS.SourceError(f"gh run list returned {len(rows)} rows = --limit {limit} for {created}; window truncated")
    return rows


def load_commits_json(path: str) -> list[dict]:
    rows = json.loads(Path(path).read_text())
    return [{"sha": c["sha"].lower(), "at": parse_ts(c["at"]), "subject": c["subject"],
             "body": c.get("body", "")} for c in rows]


def load_labels(path: Path) -> dict[str, dict]:
    """First-red sha prefix -> {class, reason, ref}. A missing or unreadable file is
    a source error, never "no labels": unlabelled, the classified flaky reds count
    again and the loop files a false miss (PR #1326 review, major)."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise MS.SourceError(f"labels {path}: {exc}")
    return {k.lower(): v for k, v in (data.get("labels") or {}).items()}


# ---- attribution and counting ---------------------------------------------

def attribute_red(runs: list[dict]) -> list[dict]:
    """Every failed push run, with first_red = head sha of the first failing run of
    its streak in the same workflow. A run on main after a red one fails on the
    same breakage until a green run; counting each of them against the commit it
    happened to run on blamed the wrong PR (ASK-7038 triage)."""
    out, first = [], {}
    for r in sorted(runs, key=lambda x: x["createdAt"]):
        wf, concl = r.get("workflowName", ""), r.get("conclusion")
        if concl == "failure":
            first.setdefault(wf, r.get("headSha", ""))
            out.append({**r, "first_red": first[wf]})
        elif concl == "success":
            first.pop(wf, None)
        # cancelled / skipped / in progress neither starts nor ends a streak.
    return out


def nightly_red(runs: list[dict], now: datetime) -> list[dict]:
    """Scheduled workflows on main whose latest settled runs failed on at least
    NIGHTLY_MIN_NIGHTS distinct days in a row, newest first.

    WHY (ASK-7794). ci_red counts push runs only. Nightly gates, the home of every
    tree-wide check, failed every night from 2026-12-12 to 2026-12-20 (and 44 of
    50 nights since 2026-11-01) while this loop read "healthy": a scheduled red is
    nobody's push, so it never entered the count. Days, not runs: Heartbeat runs
    many times a day, and one bad hour must not read as a streak.

    A workflow whose newest settled run is older than WINDOW is skipped: a disabled
    or deleted schedule must not alert forever on its last result."""
    by_wf: dict[str, list[dict]] = {}
    for r in runs:
        # Runs after `now` are ignored so a --now replay judges the board as it was.
        if r.get("conclusion") in ("failure", "success") and parse_ts(r["createdAt"]) <= now:
            by_wf.setdefault(r.get("workflowName", ""), []).append(r)
    out = []
    for wf, rows in sorted(by_wf.items()):
        rows.sort(key=lambda x: x["createdAt"], reverse=True)
        if now - parse_ts(rows[0]["createdAt"]) > WINDOW:
            continue
        streak = []
        for r in rows:
            if r["conclusion"] != "failure":
                break  # a green run ends the streak
            streak.append(r)
        nights = sorted({r["createdAt"][:10] for r in streak})
        # Distinct UTC dates alone are not enough: two Heartbeat failures 6 hours
        # apart across UTC midnight are two dates and one bad evening (PR #1336
        # review r1). The streak must also span NIGHTLY_SPAN per extra night.
        span = parse_ts(streak[0]["createdAt"]) - parse_ts(streak[-1]["createdAt"]) if streak else timedelta(0)
        if len(nights) >= NIGHTLY_MIN_NIGHTS and span >= NIGHTLY_SPAN * (NIGHTLY_MIN_NIGHTS - 1):
            first = streak[-1]
            out.append({"workflow": wf, "nights": len(nights), "first_red_at": first["createdAt"],
                        "first_red": (first.get("headSha") or "")[:10], "last_run": streak[0].get("databaseId")})
    return out


def nightly_alert_line(row: dict) -> str:
    # Workflow name + numbers + shas only: alert-to-linear strips digits and shas,
    # so each workflow keeps one fingerprint and a repeat lands on its open ticket.
    return (f"review-outcome-loop: scheduled workflow {row['workflow']} on main has been red "
            f"{row['nights']} nights running (minimum {NIGHTLY_MIN_NIGHTS}), first red commit "
            f"{row['first_red']}, latest run {row['last_run']}. Read the failed step of the latest "
            f"run and fix main. (ASK-7794)")


def label_for(sha: str, labels: dict[str, dict]) -> dict | None:
    sha = (sha or "").lower()
    for prefix, lab in labels.items():
        if prefix and sha.startswith(prefix):
            return lab
    return None


def rca_cites(rca_dir: Path | None, merged_at: dict[int, datetime], start: datetime, end: datetime) -> list[str]:
    # A missing folder or an unreadable RCA is a source error, not zero RCAs: a run
    # that skipped the measurement must not exit 0 (PR #1326 review, major).
    if not rca_dir or not rca_dir.is_dir():
        raise MS.SourceError(f"RCA folder {rca_dir} is not a readable directory")
    hits = []
    for f in sorted(rca_dir.glob("*.md")):
        m = RCA_DATE_RE.search(f.name)
        if not m:
            continue
        day = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc)
        if not (start <= day < end):
            continue
        try:
            text = f.read_text(errors="replace")
        except OSError as exc:
            raise MS.SourceError(f"RCA {f}: {exc}")
        # +1 day of slack: the filename date is Pacific, mergedAt is UTC, and a PR
        # merged on the evening of the RCA's day reads as the next UTC day.
        day_end = day + timedelta(days=2)
        cited = {int(n) for n in PR_CITE_RE.findall(text)}
        if any(n in merged_at and merged_at[n] < day_end <= merged_at[n] + RCA_RECENT + timedelta(days=2)
               for n in cited):
            hits.append(f.name)
    return hits


def count(prs, commits, red, labels, rca_dir, start, end, fix_days) -> dict:
    def inside(ts: datetime) -> bool:
        return start <= ts < end

    merged = [p for p in prs if inside(p["merged_at"])]
    by_sha = {c["sha"]: c for c in commits}
    reverted, _ = MS.find_reverts(prs, commits)
    reverts = sorted(n for n, sha in reverted.items() if sha in by_sha and inside(by_sha[sha]["at"]))
    refixed = MS.find_refixes(prs, prs, fix_days)
    merged_at = {p["number"]: p["merged_at"] for p in prs}
    fixers = sorted({q for q in refixed.values() if q in merged_at and inside(merged_at[q])})
    in_win = [r for r in red if inside(parse_ts(r["createdAt"]))]
    counted, labelled = [], []
    for r in in_win:
        lab = label_for(r["first_red"], labels)
        row = {"run": r.get("databaseId"), "at": r["createdAt"], "head": r.get("headSha", "")[:10],
               "first_red": r["first_red"][:10]}
        if lab and lab.get("class") in EXCLUDED_CLASSES:
            labelled.append({**row, "class": lab["class"], "ref": lab.get("ref", "")})
        else:
            counted.append(row)
    rcas = rca_cites(rca_dir, merged_at, start, end)
    n = len(merged)
    return {
        "merges": n,
        "reverts": len(reverts),
        "reverts_per_1000": round(len(reverts) * 1000 / n, 1) if n else 0.0,
        "fix_forwards": len(fixers),
        "ci_red": len(counted),
        "rca_cites": len(rcas),
        "detail": {"reverted": reverts, "fix_forward_prs": fixers, "ci_red_runs": counted,
                   "ci_red_labelled": labelled, "rcas": rcas},
    }


def trial_count(prs, commits, red, labels, reviews: Path, repo: str, trial: dict, old: dict, now) -> dict:
    start = parse_ts(trial["start"] + "T00:00:00Z")
    merged = sorted((p for p in prs if start <= p["merged_at"] <= now), key=lambda p: p["merged_at"])
    read, unreadable = [], []
    for p in merged:
        path = reviews / f"{repo.replace('/', '_')}__pr-{p['number']}.verdict.json"
        try:
            record = json.loads(path.read_text())
            by_trial = record.get("reviewed_by") == trial["model"]
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AttributeError):
            unreadable.append(p["number"])
            continue
        if by_trial:
            read.append(p)
    read = read[-trial["window_merges"]:]
    reverted = MS.find_reverts(prs, commits)[0]
    red_oids = {r["first_red"] for r in red if (label_for(r["first_red"], labels) or {}).get("class") not in EXCLUDED_CLASSES}
    misses = [{"pr": p["number"], "why": f"reverted by {reverted[p['number']][:10]}" if p["number"] in reverted
               else "first red commit on main"} for p in read if p["number"] in reverted or p["oid"] in red_oids]
    # Off stays off: old misses leave the window, the fault does not (ASK-3829).
    stayed_off = old.get("start") == trial["start"] and old.get("off") is True
    misses = (old.get("misses") or []) if stayed_off else misses
    return {"start": trial["start"], "model": trial["model"], "read": len(read), "misses": misses,
            "unreadable": unreadable, "off": stayed_off or len(misses) >= trial["max_misses"], "counted_at": now.timestamp()}


def compare(window: dict, base: dict) -> tuple[dict, list[str]]:
    """Baseline per week, and the worse metrics. Reverts compare as a rate."""
    weeks = BASELINE / WINDOW
    per_week = {m: round(base[m] / weeks, 2) for m in METRICS}
    per_week["reverts_per_1000"] = base["reverts_per_1000"]
    worse = []
    for m in ALERTING:
        if window[m] < MIN_SAMPLE:
            continue
        now_v = window["reverts_per_1000"] if m == "reverts" else window[m]
        base_v = per_week["reverts_per_1000"] if m == "reverts" else per_week[m]
        if now_v > base_v:
            worse.append(m)
    return per_week, worse


def iso_week(ts: datetime) -> str:
    y, w, _ = ts.isocalendar()
    return f"{y}-W{w:02d}"


def alert_line(metric: str, window: dict, per_week: dict) -> str:
    # Only numbers and shas vary below; alert-to-linear strips both, so every
    # firing of one metric shares one fingerprint (see the module doc).
    if metric == "reverts":
        what = (f"{window['reverts']} reverts in the last 7 days, {window['reverts_per_1000']} per 1000 merges "
                f"vs {per_week['reverts_per_1000']} in the prior 28 days")
    else:
        what = f"{window[metric]} in the last 7 days vs {per_week[metric]} a week over the prior 28 days"
    tail = ""
    if metric == "ci_red":
        firsts = sorted({r["first_red"] for r in window["detail"]["ci_red_runs"]})
        tail = (" First red commits: " + " ".join(firsts) + ". Label a flaky or runner one in "
                "review-outcome-labels.json, or find the PR that broke main.")
    return (f"review-outcome-loop: {metric.replace('_', ' ')} on main is worse: {what} "
            f"(minimum sample {MIN_SAMPLE}).{tail} (ASK-7785)")


# ---- state and alerting ---------------------------------------------------

def read_state() -> dict:
    try:
        return json.loads((state_dir() / "review-outcome-watch.json").read_text())
    except (OSError, ValueError):
        return {}


def write_state(result: dict) -> None:
    d = state_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "review-outcome-watch.json.tmp"
    tmp.write_text(json.dumps(result, indent=2) + "\n")
    tmp.replace(d / "review-outcome-watch.json")
    with open(d / "review-outcome-watch.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(result) + "\n")


def file_alert(line: str) -> bool:
    out = subprocess.run([sys.executable, str(ALERT_SCRIPT), line], capture_output=True, text=True, timeout=300)
    sys.stderr.write(out.stderr)
    return out.returncode == 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="owner/name on GitHub")
    ap.add_argument("--checkout", default=str(HERE.parents[2]), help="local clone for git log (origin/main)")
    ap.add_argument("--rca-dir", default=None, help="RCA directory (default: <rca-root>/q-system/output/rca)")
    ap.add_argument("--rca-root", default=None, help="checkout whose q-system/output/rca holds the RCAs (default: --checkout)")
    ap.add_argument("--labels", default=str(LABELS_DEFAULT))
    ap.add_argument("--routing", default=str(HERE.parent / "model-routing.json"))
    ap.add_argument("--fix-days", type=int, default=7)
    ap.add_argument("--now", help="ISO time to evaluate at (tests); default: now")
    ap.add_argument("--prs-json", help="fixture: gh pr list JSON (tests)")
    ap.add_argument("--runs-json", help="fixture: gh run list JSON (tests)")
    ap.add_argument("--schedule-runs-json",
                    help="fixture: scheduled runs on main (tests); default: the schedule rows of --runs-json")
    ap.add_argument("--commits-json", help="fixture: commits on main (tests)")
    ap.add_argument("--reviews-dir", default=str(Path.home() / ".config/kipi/pr-reviews"),
                    help="the reviewer's records and round ledgers")
    # The one-off watch's selectors. A plist installed before ASK-7785 still passes
    # them; they are accepted and ignored so a stale install runs the loop, not exit 2.
    ap.add_argument("--head", help=argparse.SUPPRESS)
    ap.add_argument("--pr", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    now = parse_ts(a.now) if a.now else datetime.now(timezone.utc)
    win_start, base_start = now - WINDOW, now - WINDOW - BASELINE
    rca_dir = Path(a.rca_dir) if a.rca_dir else Path(a.rca_root or a.checkout) / "q-system" / "output" / "rca"
    try:
        prs = MS.load_prs(a.checkout, "main", base_start - timedelta(days=a.fix_days), 1000, a.prs_json)
        if a.commits_json:
            commits = load_commits_json(a.commits_json)
        else:
            commits, _ = MS.load_commits(a.checkout, "origin/main", base_start)
        red = attribute_red(load_runs(a.repo, base_start - timedelta(days=7), a.runs_json))
        # A fixture run never falls through to a live gh read: with --runs-json and no
        # schedule fixture, the schedule rows are the ones that file holds.
        nightly = nightly_red(load_runs(a.repo, base_start - timedelta(days=7),
                                        a.schedule_runs_json or a.runs_json, event="schedule"), now)
        labels = load_labels(Path(a.labels))
        window = count(prs, commits, red, labels, rca_dir, win_start, now, a.fix_days)
        base = count(prs, commits, red, labels, rca_dir, base_start, win_start, a.fix_days)
        read_by = readers(Path(a.reviews_dir), win_start, now)
        table = json.loads(Path(a.routing).read_text())
        trial = ((table.get("jobs") or {}).get("review") or {}).get("trial") or None
        try:
            old = json.loads((state_dir() / "review-trial.json").read_text()) if trial else {}
        except FileNotFoundError:
            old = {}
        except (OSError, ValueError) as exc:
            raise MS.SourceError(f"cannot read trial count: {exc}") from exc
        if not isinstance(old, dict):
            raise MS.SourceError("trial count is not a dict")
        measured = trial_count(prs, commits, red, labels, Path(a.reviews_dir), a.repo, trial, old, now) if trial else None
    except (MS.SourceError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"review-outcome-loop: COULD NOT READ, nothing judged: {exc}", file=sys.stderr)
        return 1
    per_week, worse = compare(window, base)
    week = iso_week(now)
    alerted = dict(read_state().get("alerted") or {})
    result = {"run_at": now.isoformat(), "mode": "rolling", "window": [win_start.isoformat(), now.isoformat()],
              "baseline": [base_start.isoformat(), win_start.isoformat()], "min_sample": MIN_SAMPLE,
              "status": "worse" if worse or nightly else "healthy", "worse": worse,
              "nightly_red": nightly, "last_7_days": window, "baseline_per_week": per_week, "readers": read_by}
    failed = []
    pending = [(m, alert_line(m, window, per_week)) for m in worse]
    pending += [(f"nightly_red:{row['workflow']}", nightly_alert_line(row)) for row in nightly]
    if measured:
        result["trial"] = measured
        d = state_dir()
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "review-trial.json.tmp"
        tmp.write_text(json.dumps(measured, indent=2) + "\n")
        tmp.replace(d / "review-trial.json")
        if measured["off"]:
            pending.append((f"trial:{measured['start']}",
                            f"review-outcome-loop: trial is off after misses on PRs {', '.join('#' + str(m['pr']) for m in measured['misses'])}. "
                            "Reviews of normal changes are back on Opus by themselves. Read the misses, then delete the trial row "
                            "or give it a new start date. (ASK-3829)"))
    for key, line in pending:
        if key in alerted and (key.startswith("trial:") or alerted[key] == week):
            continue  # already filed this ISO week; the end of a trial is said once
        if file_alert(line):
            alerted[key] = week
        else:
            failed.append(key)
    result["alerted"] = alerted
    if failed:
        result["alert_failed"] = failed
    write_state(result)
    print("review-outcome-loop: " + json.dumps({
        "status": result["status"], "worse": worse,
        "nightly_red": [f"{r['workflow']}:{r['nights']}" for r in nightly],
        "last_7_days": {k: window[k] for k in ("merges", *METRICS, "reverts_per_1000")},
        "baseline_per_week": per_week, "readers": read_by,
        "ci_red_labelled": len(window["detail"]["ci_red_labelled"]),
        "alerted_this_week": sorted(m for m, w in alerted.items() if w == week)}))
    if failed:
        print(f"review-outcome-loop: worse on {failed}, and the alert did not file", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
