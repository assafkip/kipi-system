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
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER = HERE / "issue_runner.py"
SPLIT = HERE.parents[1] / "prd-os/scripts/prd_split.py"
SHOWN = 1500   # characters of a step's output that are printed
FLOOR_MB = 5120   # disk_janitor.FLOOR_GB, the fleet's one disk stop; a test holds the two equal
COPIES = "kipi-road-walk"   # one folder in the temp dir, so a leftover is findable


class Stop(Exception):
    """A step failed; its output is already printed."""


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True)
    if r.returncode != 0:
        print(f"git {' '.join(args)}: exit {r.returncode}\n{r.stderr.strip()}")
        raise Stop
    return r.stdout.strip()


def _run(argv: list[str], tree: Path, env: dict | None = None) -> subprocess.CompletedProcess:
    """subprocess.run, with the whole process group killed when the walk is stopped. A check runs
    under a shell under the runner; killing only the runner leaves the check writing in the copy."""
    p = subprocess.Popen(argv, cwd=str(tree), env=env, text=True, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = p.communicate()
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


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


def _stopped(signum, _frame):
    raise SystemExit(128 + signum)


def _step(name: str, argv: list[str], tree: Path) -> str:
    # The session's own project variable would send a deployed tool to the session's tree.
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    started = time.monotonic()
    r = _run([sys.executable, *argv], tree, env)
    out = (r.stdout + (r.stderr if r.returncode else "")).strip()
    print(f"[{name}] exit {r.returncode} in {time.monotonic() - started:.0f}s\n"
          f"{out if len(out) <= SHOWN else out[:SHOWN] + ' ...'}\n", flush=True)
    if r.returncode != 0:
        raise Stop
    return r.stdout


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
    _step("split", [str(SPLIT), "--repo-root", str(tree), "--from-linear", ticket,
                    "--from-diff", base], tree)
    _step("load", [*run, "load", ticket], tree)
    _step("approve", [*run, "approve"], tree)
    # Before verify, which refuses a ticket whose break was never made. A change with no code in
    # it has nothing to break, and verify says that itself.
    broke = _run([sys.executable, *run, "mutant", "without-the-change", "--revert-change"], tree)
    print(f"[break] exit {broke.returncode}\n{(broke.stdout or broke.stderr).strip()[:SHOWN]}\n", flush=True)
    _step("verify", [*run, "verify"], tree)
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
    except Stop:
        print(f"NOT WALKED: {args.ticket} stopped at the step above. State kept in {box}")
        return 1
    print(f"WALKED: {args.ticket} closed. Receipt: {closed['receipt']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
