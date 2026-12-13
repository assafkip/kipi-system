#!/usr/bin/env python3
"""instance-mirror-push.py -- copy each instance's unpushed local commits to its PRIVATE origin.

Usage:
    instance-mirror-push.py            push, then print one line per repo
    instance-mirror-push.py --dry-run  report what would be pushed, push nothing

WHY (ASK-2928, ASK-6508). The fleet updater and auto-commit write to each instance's
local branch and nothing ever pushes it (kipi-update.sh names the same scar at
--refuse-unlanded-sync). Measured 2026-12-13: 13 of 14 instances held unpushed commits,
about 1,100 in all, Alice 173 and accountant 222, some two months old. Those commits
existed on one disk only, and fleet-health-daily.py filed them as stranded every day.

WHAT IT DOES. For every live registry instance whose origin is a PRIVATE GitHub repo,
every local branch with commits on no remote is pushed to refs/kipi-mirror/<branch>,
never forced. After a push it writes refs/remotes/kipi-mirror/<branch> locally, so
`git log --not --remotes` (and the stranded detector, which reads exactly that) sees
the commits as backed up.

WHY A CUSTOM REF AND NOT A BRANCH. A refs/heads/* push fires push-event CI in the
instance repo every run, and a branch shows up as work in progress. refs/kipi-mirror/*
is a backup, not a branch. The local tracking copy sits under the pseudo-remote
`kipi-mirror`, not `origin`, so `git fetch --prune origin` never deletes it.

WHAT IT NEVER DOES. It never moves a local branch, never merges, never forces. A
rejected push (the local branch was rewound) is reported and left alone. A public or
unknown remote gets no push: instance exhaust (session memory, client state) must not
leave the machine for a public repo. An unknown visibility pushes nothing and
exits 1.

Exit: 0 when every attempted push landed (skips included), 1 when any push failed.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[2]
MIRROR_REF = "refs/kipi-mirror/"
LOCAL_REF = "refs/remotes/kipi-mirror/"
GITHUB_SLUG = re.compile(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$")


def git(repo, *args, timeout=120) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, timeout=timeout)


def fleet_repos(registry: Path) -> list:
    """Live, skeleton-managed registry instances. Same filter as fleet-health-daily."""
    try:
        entries = json.loads(registry.read_text()).get("instances", [])
    except (OSError, ValueError):
        return []
    repos = []
    for entry in entries:
        if str(entry.get("status", "")).startswith("merged"):
            continue
        if entry.get("skeleton_managed") is False:
            continue
        path = Path(entry.get("path", ""))
        if (path / ".git").exists() and path not in repos:
            repos.append(path)
    return repos


def origin_slug(repo) -> str | None:
    url = git(repo, "remote", "get-url", "origin")
    if url.returncode != 0:
        return None
    match = GITHUB_SLUG.search(url.stdout.strip())
    return match.group(1) if match else None


def gh_visibility(slug: str) -> str:
    """'private', 'public', or 'unknown'. Any failure is 'unknown': nothing is pushed."""
    try:
        out = subprocess.run(["gh", "api", f"repos/{slug}", "--jq", ".visibility"],
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    value = out.stdout.strip().lower()
    return value if out.returncode == 0 and value in ("private", "public") else "unknown"


def unpushed_branches(repo) -> list:
    """Local branches holding at least one commit that no remote-tracking ref holds."""
    refs = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    if refs.returncode != 0:
        raise RuntimeError(f"for-each-ref failed: {refs.stderr.strip()[:200]}")
    branches = []
    for branch in refs.stdout.split():
        count = git(repo, "rev-list", "--count", f"refs/heads/{branch}", "--not", "--remotes")
        if count.returncode != 0:
            raise RuntimeError(f"rev-list {branch} failed: {count.stderr.strip()[:200]}")
        if int(count.stdout.strip() or 0) > 0:
            branches.append(branch)
    return branches


def mirror_branch(repo, branch: str) -> str:
    """Push one branch to its mirror ref. Returns 'pushed' or 'rejected: <why>'."""
    sha = git(repo, "rev-parse", f"refs/heads/{branch}").stdout.strip()
    push = git(repo, "push", "--porcelain", "origin",
               f"{sha}:{MIRROR_REF}{branch}", timeout=600)
    if push.returncode != 0:
        # why never --force: a rejection means the local branch was rewound past what
        # the mirror holds. Forcing would drop the only off-machine copy of those commits.
        return "rejected: " + (push.stderr.strip() or push.stdout.strip())[-200:]
    git(repo, "update-ref", f"{LOCAL_REF}{branch}", sha)
    return "pushed"


def mirror_repo(repo, visibility_of, dry_run: bool) -> dict:
    """One repo's row: {repo, status, branches: {branch: result}}."""
    row = {"repo": str(repo), "status": "ok", "branches": {}}
    slug = origin_slug(repo)
    if not slug:
        row["status"] = "skipped: origin is not a GitHub repo"
        return row
    visibility = visibility_of(slug)
    if visibility == "unknown":
        # why failed, not skipped: under launchd a missing `gh` made every repo unknown,
        # and a run that skips all of them must not exit 0 as if it had nothing to do.
        row["status"] = f"failed: visibility of {slug} unknown; pushed nothing"
        return row
    if visibility != "private":
        row["status"] = f"skipped: {slug} is {visibility}"
        return row
    for branch in unpushed_branches(repo):
        row["branches"][branch] = "would push" if dry_run else mirror_branch(repo, branch)
    if any(v.startswith("rejected") for v in row["branches"].values()):
        row["status"] = "failed"
    return row


def run(repos, visibility_of=gh_visibility, dry_run=False) -> list:
    rows = []
    for repo in repos:
        try:
            rows.append(mirror_repo(repo, visibility_of, dry_run))
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            rows.append({"repo": str(repo), "status": f"failed: {exc}", "branches": {}})
    return rows


def print_rows(rows) -> None:
    for row in rows:
        branches = ", ".join(f"{b} {r}" for b, r in row["branches"].items()) or "nothing unpushed"
        line = row["status"] if row["status"].startswith(("skipped", "failed:")) else branches
        print(f"{Path(row['repo']).name}: {line}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--registry", default=str(REPO_ROOT / "instance-registry.json"))
    args = parser.parse_args(argv)
    rows = run(fleet_repos(Path(args.registry)), visibility_of=gh_visibility,
               dry_run=args.dry_run)
    print_rows(rows)
    return 1 if any(r["status"].startswith("failed") for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
