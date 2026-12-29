#!/usr/bin/env python3
"""Refuse a lessons push whose BRANCH carries a path outside the lessons allowlist.

Called by the weekly lessons cloud routine (chief `cloud/lessons-weekly.md`,
step 5) right before `git push`. Exit 0 = every changed path is a lesson or the
ledger. Exit 2 = refused, offending paths on stderr. Exit 3 = the diff could not
be computed (no origin/main, not a repo); the caller stops on any non-zero.

Why a branch diff and not the staged set (sp-368fb6f6): the routine's old check
was `git diff --cached`. On 2026-10-04 the cloud session's own Stop hook
committed `q-system/memory/.sycophancy-monthly-stamp` onto the lessons branch
AFTER that check ran, and it reached PR #515 on this PUBLIC repo. A path that is
already committed is never staged, so the staged check could not see it. This
reads every commit in `origin/main..HEAD`, not the net diff: a file added then
deleted nets to zero in `origin/main...HEAD`, but the push still publishes the
blob, permanently, on a public repo (chief #81 review, major 1).

`--no-renames`: with rename detection a moved file reports only its new name,
so a non-lesson file renamed INTO q-system/lessons/ would hide the deletion of
its old public path. Deletions count as changes: removing a public file is a
publish too.
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

ALLOWED = re.compile(r"^(q-system/lessons/[^/]+\.md|lesson-candidates/\.processed\.json)$")
LEDGER = "lesson-candidates/.processed.json"
ORDER_PREFIX = "ASK-2736-lessons-"
ORDER_RECORD = re.compile(r"\.prd-os/(issues/ASK-2736-lessons-[a-z0-9-]+\.md|reviews/ASK-2736-lessons-[a-z0-9-]+\.(md|json))")
RECEIPT = re.compile(r"\.prd-os/receipts\.d/[^/]+\.jsonl")


def changed_paths(base: str, repo: str) -> list[str]:
    out = subprocess.run(
        ["git", "-C", repo, "log", "-m", "--name-only", "--no-renames", "-z", "--pretty=format:",
         f"{base}..HEAD"],
        capture_output=True, check=True,
    ).stdout.decode("utf-8", "surrogateescape")
    return sorted({p.strip("\n") for p in out.split("\0") if p.strip("\n")})


def order_record(path: str, repo: str) -> bool:
    """Is this a record of a lessons order (ASK-3829)? A receipt's name does not say whose it is, its rows do."""
    if ORDER_RECORD.fullmatch(path):
        return True
    if not RECEIPT.fullmatch(path):
        return False
    try:
        out = subprocess.run(["git", "-C", repo, "show", f"HEAD:{path}"], capture_output=True, check=True).stdout
        rows = [json.loads(line) for line in out.decode().splitlines() if line.strip()]
        return bool(rows) and all(str(row["issue_id"]).startswith(ORDER_PREFIX) for row in rows)
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError):
        return False


def ticket(repo: str, base: str, title: str) -> dict:
    """The ticket prd_road.py makes this branch's order from. Its check names what the branch adds."""
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True, text=True).stdout
    fork = git("merge-base", base, "HEAD").strip()
    new = json.loads(git("show", f"HEAD:{LEDGER}"))
    old = json.loads(git("show", f"{fork}:{LEDGER}")) if git("ls-tree", fork, "--", LEDGER) else {}
    added = git("diff", "--diff-filter=A", "--no-renames", "--name-only", fork, "HEAD", "--", "q-system/lessons")
    names = [k for k, row in new.items() if old.get(k) != row] + sorted(p for p in added.splitlines() if ALLOWED.match(p))
    if not names:
        raise ValueError("the branch adds no lesson and no ledger row")
    check = shlex.join(["python3", "q-system/.q-system/scripts/lessons-push-guard.py", "--rows", *names])
    return {"title": title, "description": f"## Definition of Ready\n**Check:** `{check}`\n"}


def missing_rows(repo: str, names: list[str]) -> list[str]:
    """The order's own check. A lesson whose source has no ledger row is distilled and published a second time."""
    rows = json.loads((Path(repo) / LEDGER).read_text())
    lessons = {row.get("lesson_id") for row in rows.values()}
    return [n for n in names if (Path(n).stem not in lessons if "/" in n else n not in rows)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--ticket", metavar="TITLE", help="print the ticket for this branch's order")
    ap.add_argument("--rows", nargs="+", metavar="KEY|LESSON", help="exit 2 when the ledger lacks one of these")
    a = ap.parse_args(argv)
    if a.ticket or a.rows:
        try:
            if a.ticket:
                print(json.dumps(ticket(a.repo, a.base, a.ticket)))
                return 0
            missing = missing_rows(a.repo, a.rows)
        except (subprocess.CalledProcessError, OSError, ValueError, AttributeError) as e:
            missing = [f"no answer: {e}"]
        for name in missing:
            print(f"lessons-push-guard: not in {LEDGER}: {name}", file=sys.stderr)
        return 2 if missing else 0
    try:
        paths = changed_paths(a.base, a.repo)
    except (subprocess.CalledProcessError, OSError) as e:
        err = getattr(e, "stderr", b"") or b""
        print(f"lessons-push-guard: cannot diff {a.base}...HEAD: "
              f"{err.decode(errors='replace').strip() or e}", file=sys.stderr)
        return 3
    bad = [p for p in paths if not ALLOWED.match(p) and not order_record(p, a.repo)]
    if bad:
        print(f"REFUSED: {len(bad)} path(s) on this branch are outside the lessons allowlist:",
              file=sys.stderr)
        for p in bad:
            print(f"  {p}", file=sys.stderr)
        return 2
    print(f"lessons-push-guard: ok, {len(paths)} path(s), all lessons, the ledger or their order")
    return 0


if __name__ == "__main__":
    sys.exit(main())
