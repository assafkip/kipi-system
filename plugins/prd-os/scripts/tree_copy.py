"""A deliberate break runs in a copy of the tree, never in the tree itself (ASK-7973).

WHY. On 2026-12-24 two commits of PR 1648 (d1d365695, f19ff245e) carried a break: a break run was
editing the file while the commit was made. A reviewer read the same tree for 47 seconds of another
one. Putting the file back afterwards cannot help either of them.

The copy is a git worktree of its own, so `git add` or `git checkout` in a check cannot reach the
real index. It holds everything the tree holds: uncommitted edits, untracked and ignored files, and
the index. Not `.claude/worktrees`: those are other people's trees.

A process killed outright leaves the copy in the temp folder. The real tree is untouched then too.

Twin: plugins/kipi-dsse/scripts/tree_copy.py, byte-identical (test_tree_copy.py holds it).
"""
from __future__ import annotations

import contextlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path



def _git(at, *args: str) -> str:
    # No hooks: a checkout hook of the repo has no business with a copy.
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(at), *args],
                          check=True, capture_output=True, text=True).stdout.strip("\n")


def _own(at, name: str) -> Path:
    """A path in the git folder of this one worktree."""
    return Path(_git(at, "rev-parse", "--path-format=absolute", "--git-path", name))


def tree_of(path) -> str:
    """The root of the git working tree that holds the file `path`, or "" when there is none."""
    try:
        return _git(Path(path).resolve().parent, "rev-parse", "--show-toplevel")
    except (OSError, subprocess.CalledProcessError):
        return ""


def moved(text: str, top: str, copy: str) -> str:
    """`text` with the tree's own path swapped for the copy's. /a/tree-2 is not inside /a/tree."""
    return re.sub(re.escape(top) + r"(?![\w.-])", lambda _m: copy, text)


@contextlib.contextmanager
def tree_copy(top):
    """Yield the root of a full copy of the tree at `top`. Raises when it cannot be made."""
    top = str(top)
    # A worker's timeout sends SIGTERM, which skips `finally` and would leave the copy behind.
    before = {s: signal.signal(s, lambda n, _f: sys.exit(128 + n)) for s in (signal.SIGTERM, signal.SIGHUP)}
    box = Path(tempfile.mkdtemp(prefix="kipi-break-")).resolve()
    copy = box / Path(top).name
    clone = ["-c"] if sys.platform == "darwin" else ["--reflink=auto"]
    try:
        _git(top, "worktree", "add", "-q", "--no-checkout", "--detach", str(copy), "HEAD")
        for entry in sorted(Path(top).iterdir()):
            if entry.name == ".git":
                continue
            what, into = [entry], copy
            if entry.name == ".claude" and entry.is_dir() and not entry.is_symlink():
                into = copy / ".claude"
                into.mkdir()
                what = [e for e in sorted(entry.iterdir()) if e.name != "worktrees"]
            if what:
                subprocess.run(["cp", "-RPp", *clone, *map(str, what), str(into)],
                               check=True, capture_output=True, text=True)
        if _own(top, "index").exists():
            shutil.copy2(_own(top, "index"), _own(copy, "index"))
        yield str(copy)
    finally:
        subprocess.run(["git", "-C", top, "worktree", "remove", "--force", str(copy)], capture_output=True)
        shutil.rmtree(box, ignore_errors=True)
        for sig, handler in before.items():
            signal.signal(sig, handler)
