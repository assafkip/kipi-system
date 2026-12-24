#!/usr/bin/env python3
"""skeleton_bytes.py -- is this file's content the skeleton's own, or an instance's edit? (ASK-7575)

WHY ONE FILE. Three places need the same answer about a synced path, and before this
each one treated the skeleton's own bytes as if a person had written them:
  * checkout-follow.py held consulting's main checkout for a week on two files whose local
    version was byte for byte the skeleton's.
  * kipi-update.sh's carry would have put the skeleton's version over 16 files that workers
    had edited on consulting's origin/main, with no line saying so.
  * pr-review-agent.sh sent 673 files already reviewed in kipi-system to a second model
    review. It asked for changes in skeleton code that the carry PR cannot change.

The answer is git's, never a guess: a blob is the skeleton's when kipi-system's main held
that blob at that path in some commit.

  edited --repo R --base REF [--skeleton S]          paths on stdin (NUL separated); prints,
        NUL separated, each one whose content at REF the skeleton never held.
  carry-ok --repo R --base REF --head REF [--skeleton S]
        exit 0 and one line when every file the PR changes is the skeleton's content at ONE
        commit of its origin/main and none of them overwrites an instance's edit.
        exit 1 and the reason otherwise; exit 2 when git could not answer.
  refused --repo R --head REF [--skeleton S]          a PR's paths on stdin (NUL separated);
        exit 3 and prints each one that holds work for kipi-system, NUL separated; exit 0 when
        there is none. Any other exit is no answer, a crash (1) included.
"""
from __future__ import annotations

import argparse
import functools
import importlib.util
import os
import re
import subprocess
import sys

SKELETON = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
# How far back carry-ok looks for the one commit a carry copies. A carry is rebuilt daily.
MAX_COMMITS = 300
_CLAUDE_MD = re.compile(r"\.claude/(agents|output-styles|rules)/[^/]+\.md")
_GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")


def git(repo: str, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV}
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, env=env, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"git {args[0]} in {repo}: {r.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return r.stdout.decode("utf-8", "surrogateescape")


def blobs_at(repo: str, ref: str) -> dict[str, str]:
    """path -> "mode blob" at ref. The mode counts: a dropped exec bit is a change."""
    out = {}
    for row in git(repo, "ls-tree", "-r", "-z", ref).split("\0"):
        if row:
            meta, path = row.split("\t", 1)
            mode, _type, blob = meta.split()
            out[path] = f"{mode} {blob}"
    return out


def main_ref(skeleton: str) -> str:
    """origin/main when the skeleton has it: only merged, reviewed commits count."""
    try:
        git(skeleton, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}")
        return "refs/remotes/origin/main"
    except RuntimeError:
        return "HEAD"


@functools.lru_cache(maxsize=4)
def shipped(skeleton: str) -> dict[str, frozenset]:
    """path -> every "mode blob" kipi-system's main ever held there.

    kipi-update-shipped-blobs.py's map, not a second reading of the history: that file is
    how kipi-update.sh already decides whether an instance is ahead of the skeleton."""
    src = os.path.join(SKELETON, "kipi-update-shipped-blobs.py")
    if not os.path.isfile(src):
        raise RuntimeError(f"{src} is missing, so no file can be called the skeleton's")
    spec = importlib.util.spec_from_file_location("kipi_update_shipped_blobs", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        entries = mod.shipped_entries(skeleton, main_ref(skeleton))
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"git log in {skeleton} failed") from exc
    out: dict[str, set] = {}
    for path, mode, blob in entries:
        out.setdefault(path, set()).add(f"{mode} {blob}")
    return {p: frozenset(b) for p, b in out.items()}


def unlanded(entries: dict[str, str], skeleton: str = SKELETON) -> list[str]:
    """Which of a project's files the next sync would destroy: work kipi-system's main never held.

    `entries` is path -> "mode blob", as blobs_at gives it. Two ways to lose work: a shared file
    the project changed is written over, and a file only the project has inside a shipped plugin
    is deleted, because kipi-update.sh copies those folders with --delete. In q-system/ the sync
    puts back a project's own file, but not one kipi-system once shipped and retired
    (kipi-update-preserve-scan.py). From .claude/ it copies the .md files of three folders that
    kipi-system ships today, and deletes nothing.
    One rule for the follower that waits for these files and for the carry that lands them."""
    src = os.path.join(SKELETON, "q-system", ".q-system", "scripts", "change-size.py")
    spec = importlib.util.spec_from_file_location("change_size_for_skeleton_bytes", src)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    ever, today = shipped(skeleton), blobs_at(skeleton, main_ref(skeleton))
    return sorted(p for p, e in entries.items()
                  if e not in ever.get(p, ())
                  and (mod.is_synced(p) and (p in ever or p.startswith("plugins/"))
                       or p in today and _CLAUDE_MD.fullmatch(p)))


def refused(repo: str, head: str, paths: list[str], skeleton: str = SKELETON) -> list[str]:
    """Which of a PR's files hold work the next sync would undo, so the PR may not merge them.

    ASK-7405: 19 shared files were built and merged on projects' mains by 2026-12-23. Nothing
    carried them to kipi-system, and the sync puts the old file back. A deletion counts too.
    kipi-system itself is not judged: there a shared file is where it belongs."""
    at = blobs_at(repo, head)
    if "kipi-update-shipped-blobs.py" in at:
        return []
    today = blobs_at(skeleton, main_ref(skeleton))
    return unlanded({p: at.get(p, "deleted") for p in paths if p in at or p in today}, skeleton)


def is_skeletons(skeleton: str, path: str, entry: str) -> bool:
    return entry in shipped(skeleton).get(path, ())


def edited(repo: str, base: str, paths: list[str], skeleton: str = SKELETON) -> list[str]:
    at = blobs_at(repo, base)
    return [p for p in paths if p in at and not is_skeletons(skeleton, p, at[p])]


def carry_ok(repo: str, base: str, head: str, skeleton: str = SKELETON) -> tuple[bool, str]:
    fork = git(repo, "merge-base", base, head).strip()
    old, new = blobs_at(repo, fork), blobs_at(repo, head)
    changed = sorted(p for p in set(old) | set(new) if old.get(p) != new.get(p))
    if not changed:
        return False, "the PR changes no file"
    lost = edited(repo, base, changed, skeleton)
    if lost:
        return False, (f"it overwrites {len(lost)} file(s) edited on the base that the skeleton never held: "
                       + ", ".join(lost[:5]))
    best = None
    for c in git(skeleton, "rev-list", "--first-parent", f"--max-count={MAX_COMMITS}", main_ref(skeleton)).split():
        at = blobs_at(skeleton, c)
        off = [p for p in changed if new.get(p) != at.get(p)]
        if not off:
            return True, f"{len(changed)} file(s) identical to kipi-system main {c[:12]}"
        if best is None or len(off) < len(best):
            best = off
    return False, f"{len(best or changed)} file(s) are not the skeleton's: " + ", ".join((best or changed)[:5])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("edited", "carry-ok", "refused"))
    ap.add_argument("--repo", required=True)
    ap.add_argument("--base", default="")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--skeleton", default=SKELETON)
    a = ap.parse_args(argv)
    try:
        if a.cmd != "carry-ok":
            paths = [p for p in sys.stdin.buffer.read().decode("utf-8", "surrogateescape").split("\0") if p]
            found = (edited(a.repo, a.base, paths, a.skeleton) if a.cmd == "edited"
                     else refused(a.repo, a.head, paths, a.skeleton))
            for p in found:
                sys.stdout.buffer.write(p.encode("utf-8", "surrogateescape") + b"\0")
            return 3 if found and a.cmd == "refused" else 0
        ok, why = carry_ok(a.repo, a.base, a.head, a.skeleton)
        print(why)
        return 0 if ok else 1
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        print(f"skeleton_bytes: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
