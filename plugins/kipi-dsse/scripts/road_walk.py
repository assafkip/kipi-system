#!/usr/bin/env python3
"""Walk one MERGED worker ticket through PRD OS from the deployed checkout (ASK-3829).

    road_walk.py --repo OWNER/NAME --pr N --ticket ASK-n [--out DIR]

This is the run step of road-03: proof that the copy of the runner the fleet uses takes an
ordinary ticket from its text and its diff to a closed receipt. The tools are the ones beside
this file. The code they judge is the PR's head, in a scratch worktree that is removed at the
end, so the deployed checkout is not edited and nothing is written to the ticket or the PR.

Each verb is the same command a person or the worker would type. A step that exits non-zero
stops the walk with that code's output shown, and the walk exits 1. It exits 0 only when `close`
wrote a receipt; the state, the receipt and the spec stay in --out (default
~/.local/state/kipi/road-walk/<ticket>-<time>).

THE COPY. A scratch worktree is about 50 MB, and on 2026-12-23 the fleet's disk fell to 3.4 GB
while walks ran beside tests. So: one walk at a time on a machine, none under 5 GB free, and the
copy goes away however the walk ends. An error or a stop signal removes it on the way out. A
kill -9 cannot, so the next walk removes what it finds before it starts: it holds the one lock,
so any copy in the folder belongs to a walk that is gone.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

import prd_road
from prd_road import HERE, RUNNER, Stop, _git, _run, _step, _stopped  # noqa: F401  (_run: its test's door)

FLOOR_MB = 5120   # disk_janitor.FLOOR_GB, the fleet's one disk stop; a test holds the two equal
COPIES = "kipi-road-walk"   # one folder in the temp dir, so a leftover is findable


def _remove(root: Path, scratch: Path) -> None:
    # --force because a walk leaves its spec and its findings in the scratch tree.
    subprocess.run(["git", "worktree", "remove", "--force", str(scratch / "tree")], cwd=str(root),
                   capture_output=True)
    shutil.rmtree(scratch, ignore_errors=True)


@contextlib.contextmanager
def scratch_tree(root: Path):
    """The path for the one copy. Refuses a second walk and a full disk; always removes it."""
    parent = Path(tempfile.gettempdir()) / COPIES
    parent.mkdir(parents=True, exist_ok=True)
    with open(parent / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another walk is running on this machine; walks run one at a time")
            raise Stop from None
        for left in parent.glob("walk-*"):
            _remove(root, left)
            print(f"removed the copy a killed walk left: {left}", flush=True)
        free = shutil.disk_usage(parent).free // 2**20
        if free < FLOOR_MB:
            print(f"{free} MB free, under the {FLOOR_MB} MB floor; no copy made")
            raise Stop
        scratch = Path(tempfile.mkdtemp(prefix="walk-", dir=parent))
        try:
            yield scratch / "tree"
        finally:
            _remove(root, scratch)
            if scratch.exists():
                print(f"THE COPY IS STILL THERE: {scratch}", flush=True)


def walk(root: Path, tree: Path, box: Path, repo: str, pr: int, ticket: str) -> dict:
    view = subprocess.run(["gh", "pr", "view", str(pr), "--repo", repo, "--json",
                           "state,headRefOid,mergeCommit"], capture_output=True, text=True)
    if view.returncode != 0:
        print(f"gh pr view: exit {view.returncode}\n{view.stderr.strip()}")
        raise Stop
    got = json.loads(view.stdout)
    if got["state"] != "MERGED":
        print(f"{repo}#{pr} is {got['state']}, and this walks merged tickets only")
        raise Stop
    head, merge = got["headRefOid"], got["mergeCommit"]["oid"]
    # A squash merge leaves the PR's head on no branch, so it is fetched by the PR's own ref.
    _git(root, "fetch", "-q", "--no-write-fetch-head", "origin", f"refs/pull/{pr}/head")
    _git(root, "worktree", "add", "-q", "--detach", str(tree), head)
    base = _git(tree, "merge-base", head, f"{merge}^1")
    print(f"tools {_git(root, 'rev-parse', '--short=12', 'HEAD')} at {root}\n"
          f"code  {head[:12]} from {base[:12]} ({repo}#{pr}, merged as {merge[:12]})\n", flush=True)

    run = [str(RUNNER), "--repo-root", str(tree), "--state-dir", str(box)]
    prd_road.open_order(tree, ticket, state_dir=box, from_diff=base)
    prd_road.verify_order(tree, ticket, state_dir=box)
    _step("import-review", [*run, "import-review", "--pr", str(pr), "--repo", repo], tree)
    _step("triage", [*run, "triage"], tree)
    # The splitter lists what the ticket asked for; the merge is what ticks it.
    spec = tree / ".prd-os/issues" / f"{ticket}.md"
    spec.write_text(spec.read_text().replace("- [ ]", "- [x]"))
    closed = json.loads(_step("close", [*run, "close"], tree))
    shutil.copy(spec, box / spec.name)
    return closed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", required=True, type=int)
    ap.add_argument("--ticket", required=True)
    ap.add_argument("--out", help="folder that keeps the state and the receipt")
    args = ap.parse_args(argv)
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=str(HERE), text=True,
                               capture_output=True, check=True).stdout.strip())
    box = Path(args.out).expanduser() if args.out else (
        Path.home() / ".local/state/kipi/road-walk"
        / f"{args.ticket}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}")
    box.mkdir(parents=True, exist_ok=True)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _stopped)
    try:
        with scratch_tree(root) as tree:
            closed = walk(root, tree, box.resolve(), args.repo, args.pr, args.ticket)
    except Stop as exc:
        print(f"NOT WALKED: {args.ticket} stopped: {exc}. State kept in {box}")
        return 1
    print(f"WALKED: {args.ticket} closed. Receipt: {closed['receipt']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
