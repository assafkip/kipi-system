#!/usr/bin/env python3
"""The one commit a fleet copy ships: main's newest commit whose GitHub tests passed (ASK-7405).

    fleet_sync_commit.py pick --repo <checkout> [--wait-min N]   move the checkout there, print it
    fleet_sync_commit.py is-picked <sha>                         exit 0: that is the day's pick

WHY. The copy shipped main's tip, whatever its tests said. Of the 20 copies up to 2026-12-24,
three shipped a commit whose tests were red (12-16, 12-19, 12-24) and three began before the
tests had ended. On 12-24 a pull request merged itself between the job's start and the copy and
turned main red. The updater then compared its tree with the tip, so a commit that landed
seconds before that check stopped the whole copy.

THE PICK IS A RECORD, AND EVERY READER ASKS IT, so no two of them can mean another commit:
  skeleton-provenance.sh     may this tree be copied: it is the pick, and the pick is on main
  fleet_sweep_current.py     does the fleet have it already
  fleet-sync-retry.py        which version does it owe a project
  setup_parts.py             are a project's shared files level
`pick` is the only writer.

A PICK LASTS A DAY. After 24 hours it is no longer a reason to copy an old tree.

IT NEVER GOES BACK. The candidates are the commits after the last pick, or after the last
commit a full copy shipped. With none of them green the last pick stands, and `pick` exits 3:
nothing newer may be copied, and an older one would take merged work out of 14 projects.

IT WAITS ONLY WHILE A WAIT CAN HELP: while a commit newer than the best green one still has its
tests running, and not past --wait-min. So lessons published by this run go out in this run
(main's tests take 6 to 12 minutes), not a day later.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CHECK = "validate"      # the test check that main's branch protection requires
POLL_S = 30
LOOK_BACK = 200         # commits; main gets about 45 a day
PICK_LASTS_H = 24
HISTORY = Path.home() / ".config/kipi/fleet-sweep-history.jsonl"


def record_path() -> Path:
    return Path(os.environ.get("KIPI_FLEET_SYNC_COMMIT")
                or Path.home() / ".local/state/kipi/fleet-sync-commit.json")


def git(repo, *args, check=True) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if r.returncode and check:
        raise RuntimeError(f"git {args[0]}: {(r.stderr.strip().splitlines() or ['failed'])[-1]}")
    return r.stdout.strip() if r.returncode == 0 else ""


def picked(since: dt.datetime | None = None) -> str:
    """The pick, or "" when there is none, it is older than a day, or it is from before `since`."""
    try:
        row = json.loads(record_path().read_text())
        at = dt.datetime.strptime(row["at"], "%Y-%m-%dT%H:%M:%S%z")
        if dt.datetime.now(dt.timezone.utc) - at > dt.timedelta(hours=PICK_LASTS_H) or (since and at < since):
            return ""
        return str(row["sha"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def last_shipped(history) -> str:
    """The commit of the newest full real copy, from the updater's own ledger."""
    try:
        lines = Path(history).read_text().splitlines()
    except (OSError, TypeError):
        return ""
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("mode") == "real" and row.get("only") == "":
            return str(row.get("skeleton_sha") or "")
    return ""


def on_main(repo, sha, tip) -> bool:
    return bool(sha) and subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", sha, tip],
                                        capture_output=True).returncode == 0


def slug_of(repo) -> str:
    m = re.search(r"github\.com[:/]([^/]+/.+?)(\.git)?$", git(repo, "remote", "get-url", "origin"))
    return m.group(1) if m else ""


def tests_of(slug: str, sha: str) -> str:
    """"green", "red" or "open" (running, not started, or GitHub gave no answer)."""
    if not slug:
        return "green"      # an origin that is not on GitHub has no tests to ask for
    r = subprocess.run(["gh", "api", f"repos/{slug}/commits/{sha}/check-runs?check_name={CHECK}&filter=latest"],
                       capture_output=True, text=True)
    try:
        runs = json.loads(r.stdout)["check_runs"]
        if not runs or any(x["status"] != "completed" for x in runs):
            return "open"
        return "green" if all(x["conclusion"] == "success" for x in runs) else "red"
    except (ValueError, KeyError, TypeError):
        return "open"


def choose(commits, tests, wait_s, sleep=time.sleep, clock=time.monotonic):
    """The newest green commit of `commits` (newest first), or "". `tests` maps a sha to a word."""
    end, known = clock() + wait_s, {}
    while True:
        for sha in commits:
            if known.get(sha, "open") == "open":
                known[sha] = tests(sha)
            if known[sha] == "red":
                continue
            if known[sha] == "green":
                return sha
            break                       # still open: it may turn green, so nothing older is taken yet
        else:
            return ""
        if clock() >= end:
            return next((s for s in commits if known.setdefault(s, tests(s)) == "green"), "")
        sleep(POLL_S)


def write(sha: str) -> None:
    path = record_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w") as fh:
        json.dump({"sha": sha, "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")}, fh)
    os.replace(tmp, path)


def pick(repo, history=None, wait_s=0, tests=None) -> tuple[int, str]:
    """(0, sha): the checkout stands on it. (3, sha): the same, and nothing newer is green.
    Raises RuntimeError when the checkout could not be read or moved."""
    dirt = git(repo, "status", "--porcelain", "--untracked-files=no")
    if dirt:
        raise RuntimeError(f"the job's tree holds tracked changes: {dirt.splitlines()[0]}")
    git(repo, "fetch", "-q", "origin", "main")
    tip, slug = git(repo, "rev-parse", "FETCH_HEAD"), slug_of(repo)
    before = [s for s in (picked(), last_shipped(history or HISTORY)) if on_main(repo, s, tip)]
    floor = before[-1] if before else ""
    if len(before) == 2 and on_main(repo, before[1], before[0]):
        floor = before[0]           # the newer of the two
    commits = git(repo, "rev-list", "--first-parent", f"--max-count={LOOK_BACK}",
                  f"{floor}..{tip}" if floor else tip).split()
    sha = choose(commits, tests or (lambda s: tests_of(slug, s)), wait_s)
    rc = 0 if sha or not commits else 3
    sha = sha or floor
    if not sha:
        raise RuntimeError("no commit on main has green tests, and none was copied before")
    git(repo, "checkout", "-q", "--detach", sha)
    write(sha)
    return rc, sha


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("pick")
    p.add_argument("--repo", required=True)
    p.add_argument("--history")
    p.add_argument("--wait-min", type=float, default=0)
    q = sub.add_parser("is-picked")
    q.add_argument("sha")
    a = ap.parse_args(argv)
    if a.verb == "is-picked":
        return 0 if a.sha and a.sha == picked() else 1
    try:
        rc, said = pick(a.repo, a.history, a.wait_min * 60)
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    print(said)
    return rc


if __name__ == "__main__":
    sys.exit(main())
