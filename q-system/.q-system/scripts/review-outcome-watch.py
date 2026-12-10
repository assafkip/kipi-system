#!/usr/bin/env python3
"""7-day outcome watch for the pass 3 reviewer prompt (ASK-6627, Job 2 step 5).

Founder ruling 2026-12-10, option 1: roll the new reviewer prompt out with no more
replays. "Isn't the whole point of what we're doing here to have less reviews?"
The safety net is outcomes on main, not review counts: if reverts, fix-forward PRs
or CI red on main get worse in the 7 days after the merge than in the 7 days
before, the prompt is reverted.

Run daily by com.kipi.review-outcome-watch. Each run:
- reads the rollout PR's merge time from GitHub (`gh pr view`), and does nothing
  but say so until it is merged;
- counts, in the 7 days before the merge and in the days since (up to 7):
  reverts (a merged PR titled "Revert ..."), fix-forward PRs (a merged PR titled
  "main red", "red main", "fix-forward" or "hotfix"), and failed push-triggered
  workflow runs on main;
- compares the count since the merge with the whole 7 days before; CI red counts
  push runs only;
- writes the result to <state>/review-outcome-watch.json and appends one line to
  <state>/review-outcome-watch.jsonl (this script is the only writer of both);
- on a worse rate, files ONE line for Sana through alert-to-linear.py naming the
  revert command, once per window. A healthy day files nothing.
After the window ends it prints "window closed" and exits 0.

Why title matching for reverts and fix-forwards: those are the shapes this repo's
merged PRs carry (measured on 126 merged PRs, 2026-11-26 to 2026-12-10: two
"Revert ..." and one "main red: ..."). A fix-forward titled some other way is not
counted; that is the honest boundary of this instrument.

Exit: 0 on healthy, pending, closed, or a filed alert. 1 when GitHub cannot be
read or the alert cannot be filed, so com.kipi.launchd-health sees a broken watch.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

WINDOW = timedelta(days=7)
REVERT_RE = re.compile(r"^\s*revert\b", re.IGNORECASE)
FIX_FORWARD_RE = re.compile(r"\b(main red|red main|main is red|fix[- ]forward|hotfix)\b", re.IGNORECASE)
METRICS = ("reverts", "fix_forwards", "ci_red")
ALERT_SCRIPT = Path(__file__).resolve().parent / "alert-to-linear.py"


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def gh_json(args: list[str]):
    out = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])} exited {out.returncode}: {out.stderr.strip()[:300]}")
    return json.loads(out.stdout or "null")


def find_pr(repo: str, head: str) -> int | None:
    """The rollout PR by its head branch, so the plist needs no PR number baked in
    (the number does not exist until the PR that ships the plist is opened)."""
    rows = gh_json(["pr", "list", "--repo", repo, "--head", head, "--state", "all",
                    "--json", "number,state", "--limit", "20"]) or []
    merged = [r["number"] for r in rows if r.get("state") == "MERGED"]
    return (merged or [r["number"] for r in rows] or [None])[0]


def merge_of(repo: str, pr: int) -> tuple[datetime | None, str]:
    info = gh_json(["pr", "view", str(pr), "--repo", repo, "--json", "mergedAt,mergeCommit"])
    merged_at = (info or {}).get("mergedAt")
    sha = ((info or {}).get("mergeCommit") or {}).get("oid") or ""
    return (parse_ts(merged_at) if merged_at else None), sha


def in_window(ts: str, start: datetime, end: datetime) -> bool:
    return start <= parse_ts(ts) < end


def count_window(prs: list, runs: list, start: datetime, end: datetime, skip_pr: int) -> dict:
    merged = [p for p in prs if p.get("mergedAt") and p.get("number") != skip_pr
              and in_window(p["mergedAt"], start, end)]
    return {
        "reverts": sum(1 for p in merged if REVERT_RE.search(p.get("title", ""))),
        "fix_forwards": sum(1 for p in merged if FIX_FORWARD_RE.search(p.get("title", ""))),
        # Push runs only (PR #1089 review, minor): 15 of 20 failures on main in the
        # captured fortnight were the scheduled Nightly gates run, which fails most
        # days whatever merged, and read a regression-free week as worse.
        "ci_red": sum(1 for r in runs if r.get("conclusion") == "failure"
                      and r.get("event") == "push"
                      and in_window(r.get("createdAt", ""), start, end)),
    }


def worse_metrics(before: dict, after: dict) -> list[str]:
    """Metrics whose count since the merge already exceeds the WHOLE 7 days before.

    Counts, not per-day rates (PR #1089 review, minor): two failures in the first
    day read as a higher rate than ten in the week before, and the alert's own
    numbers then contradicted its headline. A count comparison can only say worse
    when the post side has more events than the full pre-week; one revert or
    fix-forward against a zero week still says it.
    """
    return [m for m in METRICS if after[m] > before[m]]


def state_dir() -> Path:
    return Path(os.environ.get("KIPI_STATE_DIR") or Path.home() / ".local/state/kipi")


def write_state(result: dict) -> None:
    d = state_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "review-outcome-watch.json.tmp"
    tmp.write_text(json.dumps(result, indent=2) + "\n")
    tmp.replace(d / "review-outcome-watch.json")
    with open(d / "review-outcome-watch.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(result) + "\n")


def already_alerted(merged_at: str) -> str | None:
    """When this window's alert was filed, from the last state; None if never.

    Keyed on merged_at, not the merge sha (PR #1089 round 2, minor): gh can report
    mergeCommit null, and an empty key skipped the dedup and filed every day."""
    try:
        prev = json.loads((state_dir() / "review-outcome-watch.json").read_text())
    except (OSError, ValueError):
        return None
    if prev.get("merged_at") != merged_at:
        return None
    return prev.get("alerted_at") or None


def file_alert(line: str) -> bool:
    out = subprocess.run([sys.executable, str(ALERT_SCRIPT), line], capture_output=True, text=True, timeout=300)
    sys.stderr.write(out.stderr)
    return out.returncode == 0


def alert_line(pr: int, sha: str, before: dict, after: dict, worse: list[str]) -> str:
    how = ("git" " revert " + sha[:12]) if sha else f"revert the merge commit of PR #{pr}"
    nums = ", ".join(f"{m} {before[m]} in the 7 days before vs {after[m]} since" for m in METRICS)
    return (f"review-outcome-watch: main got worse after the pass 3 reviewer prompt (PR #{pr}): "
            f"{', '.join(worse)} up ({nums}). Revert it: {how} (ASK-6627)")


def evaluate(repo: str, pr: int, now: datetime) -> tuple[dict, str | None]:
    merged_at, sha = merge_of(repo, pr)
    if merged_at is None:
        return {"status": "pending", "detail": f"PR #{pr} not merged yet"}, None
    end = merged_at + WINDOW
    base = {"repo": repo, "pr": pr, "merge_sha": sha, "merged_at": merged_at.isoformat(),
            "window_ends": end.isoformat()}
    if now >= end + timedelta(days=1):
        return {**base, "status": "closed"}, None
    start = merged_at - WINDOW
    prs = gh_json(["pr", "list", "--repo", repo, "--state", "merged", "--base", "main",
                   "--search", f"merged:>={start.date().isoformat()}", "--limit", "1000",
                   "--json", "number,title,mergedAt"]) or []
    runs = gh_json(["run", "list", "--repo", repo, "--branch", "main", "--created",
                    f">={start.date().isoformat()}", "--limit", "1000",
                    "--json", "conclusion,createdAt,workflowName,event,status"]) or []
    post_end = min(now, end)
    before = count_window(prs, runs, start, merged_at, pr)
    after = count_window(prs, runs, merged_at, post_end, pr)
    after_days = (post_end - merged_at).total_seconds() / 86400
    worse = worse_metrics(before, after)
    result = {**base, "status": "worse" if worse else "healthy", "before": before,
              "after": after, "after_days": round(after_days, 2), "worse": worse}
    line = alert_line(pr, sha, before, after, worse) if worse else None
    return result, line


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--pr", type=int)
    who.add_argument("--head", help="the rollout PR's head branch")
    ap.add_argument("--now", help="ISO time to evaluate at (tests); default: now")
    args = ap.parse_args(argv)
    now = parse_ts(args.now) if args.now else datetime.now(timezone.utc)
    try:
        pr = args.pr or find_pr(args.repo, args.head)
        if pr is None:
            print(f"review-outcome-watch: no PR from {args.head} yet; nothing to watch")
            return 0
        result, line = evaluate(args.repo, pr, now)
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"review-outcome-watch: cannot read GitHub: {exc}", file=sys.stderr)
        return 1
    result["run_at"] = now.isoformat()
    if result["status"] == "closed":
        print(f"review-outcome-watch: window closed {result['window_ends'][:10]}; nothing to do")
        return 0
    # The alert marker survives every later run of the window, healthy ones included
    # (PR #1089 review, major: a healthy day rewrote the state without it, and the
    # next worse day filed a second ticket with a different fingerprint).
    earlier = already_alerted(result["merged_at"]) if result.get("merged_at") else None
    if earlier:
        result["alerted_at"] = earlier
        line = None
    if line:
        if not file_alert(line):
            result["alert_failed"] = True
            write_state(result)
            print("review-outcome-watch: worse, and the alert did not file", file=sys.stderr)
            return 1
        result["alerted_at"] = now.isoformat()
    write_state(result)
    print("review-outcome-watch: " + json.dumps({k: result.get(k) for k in
          ("status", "before", "after", "after_days", "worse", "window_ends", "detail") if k in result}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
