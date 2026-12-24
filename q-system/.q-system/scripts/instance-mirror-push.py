#!/usr/bin/env python3
"""instance-mirror-push.py -- copy each instance's unpushed local commits to its PRIVATE origin.

Usage:
    instance-mirror-push.py            push, then print one line per repo
    instance-mirror-push.py --dry-run  report what would be pushed, push nothing
    instance-mirror-push.py --may-carry REPO REMOTE
                                       may the updater push a sync branch there? exit 0 yes,
                                       3 no (public), 4 not known; prints the word

WHY (ASK-2928, ASK-6508). The fleet updater and auto-commit write to each instance's
local branch and nothing ever pushes it (kipi-update.sh names the same scar at
--refuse-unlanded-sync). Measured 2026-12-13: 13 of 14 instances held unpushed commits,
about 1,100 in all, Alice 173 and accountant 222, some two months old. Those commits
existed on one disk only, and fleet-health-daily.py filed them as stranded every day.

WHAT IT DOES. For every live registry instance whose origin is a PRIVATE GitHub repo,
every local branch with commits on no remote is pushed to refs/kipi-mirror/<branch>.
The mirror only moves backward with a lease, after its old tip is archived (below). After a push it writes refs/remotes/kipi-mirror/<branch> locally, so
`git log --not --remotes` (and the stranded detector, which reads exactly that) sees
the commits as backed up.

WHY A CUSTOM REF AND NOT A BRANCH. A refs/heads/* push fires push-event CI in the
instance repo every run, and a branch shows up as work in progress. refs/kipi-mirror/*
is a backup, not a branch. The local tracking copy sits under the pseudo-remote
`kipi-mirror`, not `origin`, so `git fetch --prune origin` never deletes it.

WHAT IT NEVER DOES. It never moves a local branch and never merges. It never loses a
mirrored commit: when a branch was amended or rebased past its mirror, the old mirror
tip is first kept under refs/kipi-mirror-archive/<branch>/<sha12>, and only then is
the mirror moved, with a lease on that exact old tip. A public or
unknown remote gets no push: instance exhaust (session memory, client state) must not
leave the machine for a public repo. An unknown visibility pushes nothing and
exits 1.

A branch the instance's own pre-push hook refuses is reported 'held', not failed:
the hook is that repo's deliberate gate, and no retry can change its answer (ASK-7053).

Exit: 0 when every attempted push landed (skips and held included), 1 when any push failed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[2]
MIRROR_REF = "refs/kipi-mirror/"
LOCAL_REF = "refs/remotes/kipi-mirror/"
ARCHIVE_REF = "refs/kipi-mirror-archive/"
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
# github.com must be the HOST, not the end of another name or a folder on another host: the review
# of ASK-7405 showed https://notgithub.com/o/r judged by GitHub's word on o/r. Any other shape is
# no slug, and no slug is never pushed.
GITHUB_SLUG = re.compile(r"^(?:(?:https|ssh)://(?:[\w.:%-]+@)?github\.com(?::\d+)?/|(?:[\w.-]+@)?github\.com:)"
                         r"([\w.-]+/[\w.-]+?)(?:\.git)?/?$")


class RegistryError(Exception):
    """The instance registry could not be read; the run must not look healthy."""


def git(repo, *args, timeout=120) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, timeout=timeout)


def fleet_repos(registry: Path) -> list:
    """Live, skeleton-managed registry instances. Same filter as fleet-health-daily."""
    # why raise (PR #1157 review, minor): returning [] made a missing or broken
    # registry print nothing and exit 0, the same as a healthy run with no work.
    try:
        entries = json.loads(registry.read_text())["instances"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RegistryError(f"cannot read {registry}: {exc}") from exc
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


def gh_visibility(slug: str, attempts: int = 2, pause_s: float = 5.0) -> str:
    """'private', 'public', or 'unknown'. Any failure is 'unknown': nothing is pushed.

    why a retry (PR #1157 review, minor): one transient 502 or rate limit failed the
    whole run, and launchd-health files every failing run as a ticket."""
    for attempt in range(attempts):
        value = _gh_visibility_once(slug)
        if value in ("private", "public"):
            return value
        if attempt + 1 < attempts:
            time.sleep(pause_s)
    return "unknown"


def _gh_visibility_once(slug: str) -> str:
    try:
        out = subprocess.run(["gh", "api", f"repos/{slug}", "--jq", ".visibility"],
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return out.stdout.strip().lower() if out.returncode == 0 else "unknown"


def seen_by(repo, remote: str, visibility_of=None) -> str:
    """Who can read this remote: 'private', 'public' or 'unknown' (ASK-7405).

    Every push address counts, since git pushes to all of them, and one public one is enough
    for 'public'. A folder on this machine is private. A host that is not GitHub is unknown."""
    urls = git(repo, "remote", "get-url", "--push", "--all", remote)
    seen = set()
    for url in urls.stdout.split("\n") if urls.returncode == 0 else []:
        slug = GITHUB_SLUG.search(url.strip())
        if url.startswith(("/", "file:///")):
            seen.add("private")
        elif url.strip():
            seen.add((visibility_of or gh_visibility)(slug.group(1)) if slug else "unknown")
    return next((w for w in ("public", "unknown", "private") if w in seen), "unknown")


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
    """Copy one branch to its mirror ref. Returns 'pushed', 'pushed, previous tip
    archived at <ref>', 'held: refused by pre-push hook: <line>', or 'rejected: <why>'."""
    sha = resolve_sha(repo, f"refs/heads/{branch}")
    if not sha:
        return f"rejected: cannot resolve refs/heads/{branch}"
    refspec = f"{sha}:{MIRROR_REF}{branch}"
    sent = git(repo, "push", "--porcelain", "origin", refspec, timeout=600)
    if sent.returncode != 0 and refused_by_own_hook(repo, sent, "origin", refspec):
        # why held, not failed (ASK-7053): the consulting instance's pre-push hook
        # refuses 3 branches carrying a commitment-book copy, correctly and for good
        # (a rewrite is founder decision sp-b533e7e6). Read as a rewind, it made every
        # 6h run exit 1. No tracking ref is written: a held branch is NOT backed up.
        return held(sent)
    result = "pushed" if sent.returncode == 0 else replace_rewound_mirror(repo, branch, sha)
    if result.startswith(("rejected", "held")):
        return result
    git(repo, "update-ref", f"{LOCAL_REF}{branch}", sha)
    return result


def refused_by_own_hook(repo, sent, *push_args: str) -> bool:
    """True only when the local pre-push hook alone stopped this push.

    Two facts, both required. git printed no ref status line (a remote rejection
    prints '!<TAB>src:dst<TAB>[rejected]'; a hook refusal stops before the remote
    answers). And the same refspec passes a --no-verify dry run, which sends nothing.
    why both: a network or auth failure also prints no status line, and must stay a
    failure, so the dry run proves the push goes through once the hook is out of it."""
    if any(line.startswith(("To ", "!\t", "*\t", " \t", "+\t", "-\t", "=\t"))
           for line in sent.stdout.splitlines()):
        return False
    probe = git(repo, "push", "--dry-run", "--no-verify", "--porcelain", *push_args,
                timeout=600)
    return probe.returncode == 0


def held(sent) -> str:
    return "held: refused by pre-push hook: " + first_line(sent.stderr)


def first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:160]
    return "(hook printed nothing)"


def resolve_sha(repo, rev: str) -> str:
    """A full sha, or "" when rev-parse fails.

    why checked (PR #1157 review round 2, data-loss): an empty sha turns the refspec
    "<sha>:refs/kipi-mirror/<branch>" into ":refs/kipi-mirror/<branch>", which DELETES
    the mirror on origin while the row reads "pushed"."""
    out = git(repo, "rev-parse", "--verify", "-q", f"{rev}^{{commit}}")
    sha = out.stdout.strip()
    return sha if out.returncode == 0 and FULL_SHA.match(sha) else ""


def replace_rewound_mirror(repo, branch: str, sha: str) -> str:
    """The branch was amended, rebased or reset past its mirror. Keep the old tip under
    a new archive ref first, then move the mirror with a lease on that exact old tip.

    why not reject forever (PR #1157 review, major): a plain `commit --amend` on an
    already-mirrored branch made every later run fail, and its new commits were never
    copied. why not a bare force: the old tip may be the only copy of its commits."""
    fetched = git(repo, "fetch", "-q", "origin", f"{MIRROR_REF}{branch}", timeout=600)
    if fetched.returncode != 0:
        return "rejected: cannot read the old mirror tip: " + fetched.stderr.strip()[-160:]
    old = resolve_sha(repo, "FETCH_HEAD")
    if not old:
        return "rejected: cannot resolve the fetched mirror tip"
    archive = f"{ARCHIVE_REF}{branch}/{old[:12]}"
    kept = git(repo, "push", "--porcelain", "origin", f"{old}:{archive}", timeout=600)
    # why the hook check here too (PR #1176 review, major): a branch amended after its
    # first mirror, then refused by its own hook, failed at this push every run.
    if kept.returncode != 0 and refused_by_own_hook(repo, kept, "origin", f"{old}:{archive}"):
        return held(kept)
    if kept.returncode != 0:
        return "rejected: could not archive the old tip: " + kept.stderr.strip()[-160:]
    lease = (f"--force-with-lease={MIRROR_REF}{branch}:{old}",
             "origin", f"{sha}:{MIRROR_REF}{branch}")
    moved = git(repo, "push", "--porcelain", *lease, timeout=600)
    if moved.returncode != 0 and refused_by_own_hook(repo, moved, *lease):
        return held(moved)
    if moved.returncode != 0:
        return "rejected: " + (moved.stderr.strip() or moved.stdout.strip())[-200:]
    return f"pushed, previous tip archived at {archive}"


def mirror_repo(repo, visibility_of, dry_run: bool) -> dict:
    """One repo's row: {repo, status, branches: {branch: result}}."""
    row = {"repo": str(repo), "status": "ok", "branches": {}}
    slug = origin_slug(repo)
    if not slug:
        row["status"] = "skipped: origin is not a GitHub repo"
        return row
    visibility = visibility_of(slug)
    if visibility == "private":
        # git pushes to EVERY push address, and origin_slug reads only the fetch one: a second,
        # public address got the branch while its repo was never asked about (review of ASK-7405).
        visibility = seen_by(repo, "origin", visibility_of)
        slug = f"a push address of {slug}" if visibility != "private" else slug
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


def _registry_default() -> Path:
    """The registry this job reads (ASK-7062). KIPI_INSTANCE_REGISTRY wins: kipi-job-pinned.sh
    sets it to the primary checkout's copy, which holds machine-local rows origin never
    carries, so a pinned run does not skip an active instance."""
    override = os.environ.get("KIPI_INSTANCE_REGISTRY")
    return Path(override) if override else REPO_ROOT / "instance-registry.json"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--registry", default=str(_registry_default()))
    parser.add_argument("--may-carry", nargs=2, metavar=("REPO", "REMOTE"))
    args = parser.parse_args(argv)
    if args.may_carry:
        word = seen_by(*args.may_carry)
        print(word)
        return {"private": 0, "public": 3}.get(word, 4)
    try:
        repos = fleet_repos(Path(args.registry))
    except RegistryError as exc:
        print(f"instance-mirror-push: {exc}", file=sys.stderr)
        return 1
    rows = run(repos, visibility_of=gh_visibility, dry_run=args.dry_run)
    print_rows(rows)
    return 1 if any(r["status"].startswith("failed") for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
