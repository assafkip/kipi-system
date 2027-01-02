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

CAP RATE (ASK-7786). A second table: per ISO week, PRs that hit the 3-round
review cap / PRs merged. Both sides count EVERY PR of the repo (any branch;
the capped side any state), because the reviewer's records carry no branch.
A PR counts as capped when its verdict record (<slug>__pr-N.verdict.json,
usable) shows usable_round past the cap, or at the cap and not approved, or
the reviewer's refusal marker for it exists (written when a 4th review is
refused). Its week is the record's ts, or the marker's mtime with no record.
A capped PR the ladder closed still counts: the cap fired.
Why: 7 three-round RCAs in 6 days after the 2026-12-10 reviewer-prompt
rollout, and nobody knew whether that was up or down. cap-ladder.py reads
cap_rate() over the last 4 weeks and turns its SPLIT rung off below 1 in 10.
Cap records live in --reviews (default ~/.config/kipi/pr-reviews); under
pytest that default is refused, so a test never reads the live records. An
unreadable cap source prints COULD NOT READ on the cap line and leaves the
survival table and the exit code alone.

VERDICT COVERAGE (ASK-7792). The cap rate's denominator includes every merged
PR, while its numerator only sees PRs the reviewer wrote a usable verdict for.
So each cap table also prints how many merged PRs have a usable verdict.json.
cap-ladder.py treats a cap rate measured on under 0.8 coverage as unreadable.

TRIGGER. Called by weekly-improve.sh after the weekly pass, output into
weekly-improve.log. Its exit never changes that run's exit. To switch it off,
remove the call from weekly-improve.sh.

Exit: 0 report printed, 2 usage, 3 a source could not be read.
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

GH_FIELDS = "number,headRefName,baseRefName,mergeCommit,mergedAt,title"
ASK_RE = re.compile(r"\bASK-(\d+)\b", re.IGNORECASE)
REVERTS_SHA_RE = re.compile(r"This reverts commit ([0-9a-f]{7,40})")
REVERT_TITLE_RE = re.compile(r'Revert ".*?\(#(\d+)\)"')
REVERTS_PR_RE = re.compile(r"Reverts [\w.-]+/[\w.-]+#(\d+)")


_spec = importlib.util.spec_from_file_location("cap_states_ms", os.path.join(os.path.dirname(os.path.abspath(__file__)), "cap_states.py"))
_caps = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_caps)
CAP_ROUNDS = _caps.review_rounds_max()
APPROVES = ("APPROVE", "APPROVE WITH NITS")
VERDICT_RE = re.compile(r"^(?P<slug>.+)__pr-(?P<n>\d+)\.verdict\.json$")
CAP_MARKER = "." + "round-cap-"       # the reviewer's refusal marker: <CAP_MARKER><slug_>-pr-<n>


class SourceError(Exception):
    """A source could not be read. Never turned into a zero."""


def _parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def _week_start(d: datetime) -> datetime:
    d = d.astimezone(timezone.utc)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc) - timedelta(days=d.weekday())


def load_prs(repo: str, base: str, since: datetime, limit: int, prs_json: str | None,
             gh: list | None = None, slug: str = "") -> list[dict]:
    if prs_json:
        try:
            with open(prs_json, encoding="utf-8") as fh:
                rows = json.load(fh)
        except (OSError, ValueError) as e:
            raise SourceError(f"--prs-json {prs_json}: {e}")
    else:
        # A caller's gh seam (cap-ladder.py's CAP_LADDER_GH fake) is not the network.
        if os.environ.get("PYTEST_CURRENT_TEST") and gh is None:
            raise SourceError("refused: live gh read under pytest (pass --prs-json)")
        # gh and slug: cap-ladder.py passes its own gh seam and the PR's repo (ASK-7786).
        # base "" lists every base: the cap rate's denominator is the whole repo, like its
        # numerator (PR #1324 review round 1, major). The survival table filters by base itself.
        cmd = list(gh or ["gh"]) + ["pr", "list", "--state", "merged", "--limit", str(limit),
                                    "--search", f"merged:>={since.date().isoformat()}", "--json", GH_FIELDS]
        if base:
            cmd += ["--base", base]
        if slug:
            cmd += ["-R", slug]
        try:
            r = subprocess.run(cmd, cwd=repo or None, capture_output=True, text=True, timeout=120)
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
                        "base": row.get("baseRefName") or "",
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


def _usable_verdicts(reviews: str, slug: str) -> list[tuple[int, dict]]:
    """(pr number, record) for each readable usable verdict.json of one repo."""
    if not reviews or not os.path.isdir(reviews):
        raise SourceError(f"cap records dir {reviews!r} not found")
    key = slug.replace("/", "_")
    out = []
    try:
        names = os.listdir(reviews)
    except OSError as e:
        raise SourceError(f"cap records dir {reviews}: {e}")
    for name in names:
        m = VERDICT_RE.match(name)
        if not m or m.group("slug") != key:
            continue
        try:
            with open(os.path.join(reviews, name), encoding="utf-8") as fh:
                rec = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or rec.get("usable") is not True:
            continue
        out.append((int(m.group("n")), rec))
    return out


def load_verdicts(reviews: str, slug: str) -> set[int]:
    """Merged-PR coverage's numerator: PR numbers with a usable verdict.json."""
    return {n for n, _ in _usable_verdicts(reviews, slug)}


def load_caps(reviews: str, slug: str, cap_rounds: int = CAP_ROUNDS) -> dict[int, datetime]:
    """{pr number: when its cap fired} for one repo, from the reviewer's own records.

    Read-only. A missing reviews dir is a SourceError, never an empty dict: no
    records read is not the same as no caps (the silent-zero rule above).
    """
    caps: dict[int, datetime] = {}
    for n, rec in _usable_verdicts(reviews, slug):
        rnd = rec.get("usable_round")
        if not isinstance(rnd, int):
            continue
        # Past the cap means a raise was spent, so the cap fired even when a later
        # round approved (PR #1225: 5 rounds, approved, and a three-rounds RCA).
        if rnd > cap_rounds or (rnd == cap_rounds and rec.get("verdict") not in APPROVES):
            try:
                caps[n] = _parse_ts(rec["ts"])
            except (KeyError, TypeError, ValueError):
                continue
    key = slug.replace("/", "_")
    marker = f"{CAP_MARKER}{key}-pr-"
    for d in (reviews, os.path.join(reviews, "codex")):
        try:
            found = os.listdir(d)
        except OSError:
            continue
        for name in found:
            if name.startswith(marker) and name[len(marker):].isdigit():
                n = int(name[len(marker):])
                try:
                    at = datetime.fromtimestamp(os.stat(os.path.join(d, name)).st_mtime, timezone.utc)
                except OSError:
                    continue
                caps[n] = min(caps.get(n, at), at)
    return caps


def cap_rate(prs: list[dict], caps: dict[int, datetime], start: datetime, end: datetime,
             verdicts: set[int] | None = None) -> dict:
    """Capped PRs / merged PRs in [start, end). rate None when nothing merged, never 0.

    `verdicts` is the set of PR numbers with a usable verdict.json. Coverage is
    how many merged PRs have one, so a low cap rate on thin reviewer coverage is
    not read as a healthy loop.
    """
    merged_rows = [p for p in prs if start <= p["merged_at"] < end]
    merged = len(merged_rows)
    capped = sorted(n for n, at in caps.items() if start <= at < end)
    reviewed = None if verdicts is None else sum(1 for p in merged_rows if p["number"] in verdicts)
    return {"merged": merged, "capped": capped,
            "rate": round(len(capped) / merged, 3) if merged else None,
            "reviewed": reviewed,
            "coverage": round(reviewed / merged, 3) if reviewed is not None and merged else None}


def slug_of_repo(repo: str) -> str:
    try:
        r = subprocess.run(["git", "-C", repo, "remote", "get-url", "origin"],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SourceError(f"git remote: {e}")
    m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?$", r.stdout.strip())
    if r.returncode != 0 or not m:
        raise SourceError(f"no github origin remote in {repo}")
    return m.group(1)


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
    cap = rep.get("cap_rate")
    if cap is not None:
        if cap.get("error"):
            lines.append(f"cap rate: COULD NOT READ, no rate reported: {cap['error']}")
        else:
            lines.append(f"cap rate (ASK-7786): PRs that hit the {cap['cap_rounds']}-round review cap / PRs merged, "
                         f"all PRs of {cap['slug']}, cap records {cap['reviews']}")
            lines.append("week        merged  capped  cap-rate")
            for w in cap["weeks"]:
                r = "n/a" if w["rate"] is None else f"{w['rate'] * 100:.0f}%"
                lines.append(f"{w['week']}  {w['merged']:>6}  {len(w['capped']):>6}  {r:>8}"
                              + (f"   capped #{', #'.join(str(n) for n in w['capped'])}" if w["capped"] else ""))
            coverage = "n/a" if cap.get("coverage") is None else f"{cap['coverage'] * 100:.0f}%"
            lines.append(f"verdict coverage {cap['reviewed']}/{cap['merged']} merged PRs with a usable "
                         f"verdict.json ({coverage}), all PRs of {cap['slug']}, "
                         f"last {len(cap['weeks'])} weeks")
    return "\n".join(lines)


def cap_section(a, prs: list[dict], now: datetime) -> dict:
    """The weekly cap-rate table, or {"error": why}. Never raises, never a silent zero."""
    reviews = a.reviews
    if reviews is None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return {"error": "refused: live cap records under pytest (pass --reviews)"}
        reviews = os.path.expanduser("~/.config/kipi/pr-reviews")
    try:
        slug = a.slug or slug_of_repo(a.repo)
        caps = load_caps(reviews, slug)
        verdicts = load_verdicts(reviews, slug)
    except SourceError as e:
        return {"error": str(e)}
    start = _week_start(now) - timedelta(weeks=a.weeks - 1)
    end = start + timedelta(weeks=a.weeks)
    weeks = []
    for i in range(a.weeks):
        ws = start + timedelta(weeks=i)
        weeks.append({"week": ws.date().isoformat(),
                      **cap_rate(prs, caps, ws, ws + timedelta(weeks=1), verdicts)})
    whole = cap_rate(prs, caps, start, end, verdicts)
    return {"slug": slug, "reviews": reviews, "cap_rounds": CAP_ROUNDS,
            "merged": whole["merged"], "reviewed": whole["reviewed"],
            "coverage": whole["coverage"], "weeks": weeks}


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
    ap.add_argument("--reviews", default=None,
                    help="reviewer records dir for the cap rate (default ~/.config/kipi/pr-reviews)")
    ap.add_argument("--slug", default=None, help="owner/repo for the cap rate (default: --repo's origin)")
    a = ap.parse_args(argv)
    if a.weeks < 1 or a.fix_days < 0 or a.limit < 1:
        ap.error("--weeks and --limit must be >= 1, --fix-days >= 0")
    now = _parse_ts(a.now) if a.now else datetime.now(timezone.utc)
    prefixes = a.prefixes or ["sana/"]
    ref = a.git_ref or f"origin/{a.base}"
    start = _week_start(now) - timedelta(weeks=a.weeks - 1)
    try:
        prs_all = load_prs(a.repo, "", start, a.limit, a.prs_json)
        commits, git_label = load_commits(a.repo, ref, start)
    except SourceError as e:
        print(f"merge-survival: COULD NOT READ, no rate reported: {e}", file=sys.stderr)
        return 3
    gh_label = f"--prs-json {a.prs_json}" if a.prs_json else f"gh pr list --state merged (all bases; survival keeps base {a.base}) in {a.repo}"
    # Survival is about --base (its reverts are read from origin/<base>); a row with no
    # baseRefName (an older --prs-json fixture) counts as on --base.
    prs = [p for p in prs_all if p["base"] in ("", a.base)]
    rep = report(prs, commits, prefixes, a.weeks, a.fix_days, now)
    rep["sources"] = [gh_label + f" ({len(prs)} PRs)", f"git log {git_label} ({len(commits)} commits)"]
    rep["cap_rate"] = cap_section(a, prs_all, now)
    print(json.dumps(rep, indent=1) if a.json else render(rep, rep["sources"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
