#!/usr/bin/env python3
"""merge-survival.py -- per week, how many merged fleet PRs survived (ASK-6625).

WHY. pr-owner.py auto-merges fleet PRs (200 merged 2026-11-07..12-07, 183 from
sana/ branches) and loop-exits.md says a self-merging loop has no
accepted-change signal. accept-rate.py measures review-finding dispositions,
never whether the merged change stuck. This is that signal.

WHAT IT COUNTS. A fleet PR is a merged PR whose head branch starts with a
--branch-prefix (default sana/). It did NOT survive when either:
  reverted  a later commit on the base branch names it: "This reverts commit
            <its merge sha>", 'Revert "... (#N)"', or "Reverts owner/repo#N".
  re-fixed  another PR merged within --fix-days (default 14) after it cites one
            of its ASK ids (title or head branch).
Survival rate = survived / merged, per ISO week (Monday, UTC) of the merge.
Two rates print side by side (PR #1173 review, major): "rate" counts both
classes, "no-revert" counts reverts only. Re-fixed is an UPPER BOUND: a ticket
shipped in planned stages cites one ASK id across many PRs (11 of 19 re-fixes
in the week of 2026-12-07 were ASK-6627 rollout stages, 0 reverted), so read
"no-revert" for merges that failed outright.
A week with no fleet merge prints "n/a", never 0% or 100%. A week younger than
--fix-days is marked provisional: its re-fix window is still open.
A Linear reopen is NOT counted: no local ledger records reopens, and a Linear
read belongs to a separate change (spillover filed with ASK-6625).

SOURCES, named in every report: `gh pr list --state merged` run in --repo (or
--prs-json, a file of the same JSON, for tests) and `git log <origin/base>` in
--repo. Read-only: never fetches, never writes a file.

SILENT ZERO. Any source that cannot be read (gh fails, gh output hits --limit,
git fails) exits 3 with the reason and prints no rate. A rate is printed only
when both sources were read in full. Under pytest a live gh read is refused
(exit 3) unless --prs-json is given, so a test can never reach the network.

TRIGGER. Called by weekly-improve.sh after the weekly pass, output into
weekly-improve.log. Its exit never changes that run's exit. To switch it off,
remove the call from weekly-improve.sh.

Exit: 0 report printed, 2 usage, 3 a source could not be read.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

GH_FIELDS = "number,headRefName,mergeCommit,mergedAt,title"
ASK_RE = re.compile(r"\bASK-(\d+)\b", re.IGNORECASE)
REVERTS_SHA_RE = re.compile(r"This reverts commit ([0-9a-f]{7,40})")
REVERT_TITLE_RE = re.compile(r'Revert ".*?\(#(\d+)\)"')
REVERTS_PR_RE = re.compile(r"Reverts [\w.-]+/[\w.-]+#(\d+)")


class SourceError(Exception):
    """A source could not be read. Never turned into a zero."""


def _parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def _week_start(d: datetime) -> datetime:
    d = d.astimezone(timezone.utc)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc) - timedelta(days=d.weekday())


def load_prs(repo: str, base: str, since: datetime, limit: int, prs_json: str | None) -> list[dict]:
    if prs_json:
        try:
            with open(prs_json, encoding="utf-8") as fh:
                rows = json.load(fh)
        except (OSError, ValueError) as e:
            raise SourceError(f"--prs-json {prs_json}: {e}")
    else:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            raise SourceError("refused: live gh read under pytest (pass --prs-json)")
        cmd = ["gh", "pr", "list", "--state", "merged", "--base", base, "--limit", str(limit),
               "--search", f"merged:>={since.date().isoformat()}", "--json", GH_FIELDS]
        try:
            r = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise SourceError(f"gh pr list: {e}")
        if r.returncode != 0:
            raise SourceError(f"gh pr list rc={r.returncode}: {r.stderr.strip()[:300]}")
        try:
            rows = json.loads(r.stdout)
        except ValueError as e:
            raise SourceError(f"gh pr list: unparseable output: {e}")
        # A full page means older PRs were cut off: the window is incomplete.
        if len(rows) >= limit:
            raise SourceError(f"gh pr list returned {len(rows)} rows = --limit {limit}; window truncated")
    if not isinstance(rows, list):
        raise SourceError("PR list is not a JSON list")
    out = []
    for row in rows:
        try:
            merged_at = _parse_ts(row["mergedAt"])
            oid = ((row.get("mergeCommit") or {}).get("oid") or "").lower()
            out.append({"number": int(row["number"]), "branch": row.get("headRefName") or "",
                        "title": row.get("title") or "", "merged_at": merged_at, "oid": oid})
        except (KeyError, TypeError, ValueError) as e:
            raise SourceError(f"PR row unreadable ({e}): {str(row)[:200]}")
    return out


def load_commits(repo: str, ref: str, since: datetime) -> tuple[list[dict], str]:
    """Commits on ref since the window start, plus a 'ref @ sha' label."""
    try:
        tip = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", f"{ref}^{{commit}}"],
                             capture_output=True, text=True, timeout=60)
        if tip.returncode != 0:
            raise SourceError(f"git rev-parse {ref} in {repo}: {tip.stderr.strip()[:300]}")
        r = subprocess.run(["git", "-C", repo, "log", ref, f"--since={since.isoformat()}",
                            "--format=%H%x1f%cI%x1f%s%x1f%b%x1e"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SourceError(f"git: {e}")
    if r.returncode != 0:
        raise SourceError(f"git log {ref} in {repo}: {r.stderr.strip()[:300]}")
    commits = []
    for rec in r.stdout.split("\x1e"):
        rec = rec.strip("\n")
        if not rec:
            continue
        parts = rec.split("\x1f")
        if len(parts) != 4:
            raise SourceError(f"git log record unreadable: {rec[:120]!r}")
        sha, when, subject, body = parts
        commits.append({"sha": sha.lower(), "at": _parse_ts(when), "subject": subject, "body": body})
    return commits, f"{ref} @ {tip.stdout.strip()[:12]}"


def find_reverts(prs: list[dict], commits: list[dict]) -> tuple[dict[int, str], list[str]]:
    """{pr number: reverting sha} and the subjects of revert commits with no target."""
    by_num = {p["number"]: p for p in prs}
    reverted: dict[int, str] = {}
    unattributed: list[str] = []
    for c in commits:
        text = c["subject"] + "\n" + c["body"]
        targets = set()
        for sha in REVERTS_SHA_RE.findall(text):
            targets |= {p["number"] for p in prs if p["oid"] and p["oid"].startswith(sha.lower())}
        targets |= {int(n) for n in REVERT_TITLE_RE.findall(text)}
        targets |= {int(n) for n in REVERTS_PR_RE.findall(text)}
        hit = False
        for n in targets:
            p = by_num.get(n)
            # The merge commit itself is never its own revert, and a revert
            # cannot predate what it reverts.
            if p is None or p["oid"] == c["sha"] or c["at"] < p["merged_at"]:
                continue
            reverted.setdefault(n, c["sha"])
            hit = True
        # Only a real revert shape with no resolvable target is listed. A
        # subject that merely begins with "revert" is prose (#947 adds a gate)
        # and was listed every week (PR #1173 review, minor).
        shaped = c["subject"].startswith('Revert "') or REVERTS_SHA_RE.search(text) or REVERTS_PR_RE.search(text)
        if not hit and shaped:
            unattributed.append(c["subject"][:100])
    return reverted, unattributed


def _ask_ids(p: dict) -> set[str]:
    return set(ASK_RE.findall(p["title"] + " " + p["branch"]))


def find_refixes(fleet: list[dict], prs: list[dict], fix_days: int) -> dict[int, int]:
    """{fleet pr number: the later PR that cites the same ASK id within fix_days}."""
    out: dict[int, int] = {}
    window = timedelta(days=fix_days)
    for p in fleet:
        ids = _ask_ids(p)
        if not ids:
            continue
        for q in sorted(prs, key=lambda x: x["merged_at"]):
            if q["number"] == p["number"]:
                continue
            if p["merged_at"] < q["merged_at"] <= p["merged_at"] + window and ids & _ask_ids(q):
                out[p["number"]] = q["number"]
                break
    return out


def report(prs, commits, prefixes, weeks, fix_days, now) -> dict:
    start = _week_start(now) - timedelta(weeks=weeks - 1)
    fleet = [p for p in prs if p["merged_at"] >= start and any(p["branch"].startswith(x) for x in prefixes)]
    reverted, unattributed = find_reverts(prs, commits)
    refixed = find_refixes(fleet, prs, fix_days)
    rows = []
    for i in range(weeks):
        ws = start + timedelta(weeks=i)
        we = ws + timedelta(weeks=1)
        in_week = [p for p in fleet if ws <= p["merged_at"] < we]
        rev = sorted(p["number"] for p in in_week if p["number"] in reverted)
        fix = sorted(p["number"] for p in in_week if p["number"] in refixed and p["number"] not in reverted)
        survived = len(in_week) - len(rev) - len(fix)
        rows.append({
            "week": ws.date().isoformat(), "merged": len(in_week), "reverted": rev, "refixed": fix,
            "survived": survived,
            "rate": round(survived / len(in_week), 3) if in_week else None,
            "no_revert_rate": round((len(in_week) - len(rev)) / len(in_week), 3) if in_week else None,
            "provisional": we + timedelta(days=fix_days) > now,
        })
    return {"window_start": start.date().isoformat(), "now": now.isoformat(timespec="seconds"),
            "fix_days": fix_days, "prefixes": prefixes, "weeks": rows,
            "unattributed_reverts": unattributed, "reopened": "not measured"}


def render(rep: dict, sources: list[str]) -> str:
    lines = [f"merge-survival: fleet PRs (head branch {', '.join(rep['prefixes'])}) per ISO week, "
             f"window {rep['window_start']} .. {rep['now']}, re-fix window {rep['fix_days']}d",
             "sources: " + "; ".join(sources),
             "re-fixed is an upper bound (planned multi-PR rollouts count); no-revert counts reverts only",
             "week        merged  reverted  refixed  survived  rate  no-revert"]
    for w in rep["weeks"]:
        rate = "n/a" if w["rate"] is None else f"{w['rate'] * 100:.0f}%"
        norev = "n/a" if w["no_revert_rate"] is None else f"{w['no_revert_rate'] * 100:.0f}%"
        tag = "  (provisional)" if w["provisional"] else ""
        lines.append(f"{w['week']}  {w['merged']:>6}  {len(w['reverted']):>8}  {len(w['refixed']):>7}  "
                     f"{w['survived']:>8}  {rate:>4}  {norev:>9}{tag}")
        for n in w["reverted"]:
            lines.append(f"    reverted #{n}")
        for n in w["refixed"]:
            lines.append(f"    re-fixed #{n}")
    if rep["unattributed_reverts"]:
        lines.append(f"unattributed revert commits ({len(rep['unattributed_reverts'])}), not counted:")
        lines += [f"    {s}" for s in rep["unattributed_reverts"]]
    lines.append("reopened Linear issues: not measured (no local reopen ledger)")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--repo", default=os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
    ap.add_argument("--base", default="main", help="base branch; git reads origin/<base>")
    ap.add_argument("--git-ref", default=None, help="override the git ref (default origin/<base>)")
    ap.add_argument("--weeks", type=int, default=8)
    ap.add_argument("--fix-days", type=int, default=14)
    ap.add_argument("--branch-prefix", action="append", dest="prefixes")
    ap.add_argument("--limit", type=int, default=1000)
    ap.add_argument("--prs-json", default=None)
    ap.add_argument("--now", default=None, help="ISO time, for tests")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.weeks < 1 or a.fix_days < 0 or a.limit < 1:
        ap.error("--weeks and --limit must be >= 1, --fix-days >= 0")
    now = _parse_ts(a.now) if a.now else datetime.now(timezone.utc)
    prefixes = a.prefixes or ["sana/"]
    ref = a.git_ref or f"origin/{a.base}"
    start = _week_start(now) - timedelta(weeks=a.weeks - 1)
    try:
        prs = load_prs(a.repo, a.base, start, a.limit, a.prs_json)
        commits, git_label = load_commits(a.repo, ref, start)
    except SourceError as e:
        print(f"merge-survival: COULD NOT READ, no rate reported: {e}", file=sys.stderr)
        return 3
    gh_label = f"--prs-json {a.prs_json}" if a.prs_json else f"gh pr list --state merged --base {a.base} in {a.repo}"
    rep = report(prs, commits, prefixes, a.weeks, a.fix_days, now)
    rep["sources"] = [gh_label + f" ({len(prs)} PRs)", f"git log {git_label} ({len(commits)} commits)"]
    print(json.dumps(rep, indent=1) if a.json else render(rep, rep["sources"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
