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
        commit of its origin/main, none of them overwrites an instance's edit and no file goes that
        the skeleton still has. The road judge asks copy_of, the same answer without a checkout.
        exit 1 and the reason otherwise; exit 2 when git could not answer.
  approved [--records DIR]                            how many review records are an approval by
        that proof over a remade settings.json; exit 1 when none is. Only the number: the
        order's live check goes into a public ledger, and a record's file name is a project's.
"""
from __future__ import annotations

import argparse
import functools
import glob
import importlib.util
import json
import os
import re
import subprocess
import sys

SKELETON = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
# How far back carry-ok looks for the one commit a carry copies. A carry is rebuilt daily.
MAX_COMMITS = 300
SETTINGS = ".claude/settings.json"
# In a project the first path holds what kipi-system keeps at the second; its own road.yml is another workflow.
ROAD = (".github/workflows/road.yml", "q-system/.q-system/project-road.yml")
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
        if path == ROAD[0]:
            continue        # the skeleton's own judge is not the template a project receives
        out.setdefault(path, set()).add(f"{mode} {blob}")
        if path == ROAD[1]:
            out.setdefault(ROAD[0], set()).add(f"{mode} {blob}")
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


def is_skeletons(skeleton: str, path: str, entry: str) -> bool:
    return entry in shipped(skeleton).get(path, ())


def is_edited(at: dict[str, str], path: str, skeleton: str) -> bool:
    return path in at and not is_skeletons(skeleton, path, at[path])


def edited(repo: str, base: str, paths: list[str], skeleton: str = SKELETON) -> list[str]:
    at = blobs_at(repo, base)
    return [p for p in paths if is_edited(at, p, skeleton)]


def same_merge(skeleton: str, commit: str, old: str, new: str) -> bool:
    template = "settings-template.json"
    if template not in blobs_at(skeleton, commit):
        return False
    # Outside the try: on GitHub's runner this read goes to the network, and a lost one is no answer.
    template = git(skeleton, "show", f"{commit}:{template}")
    spec = importlib.util.spec_from_file_location("ksm", os.path.join(SKELETON, "kipi-settings-merge.py"))
    merge = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(merge)
        template, old, new = (json.loads(x) for x in (template, old, new))
        # As text: in Python True == 1, so a changed type passed as the merge (PR 1717 review).
        made = merge.merge_settings(template, old)
        return json.dumps(made, sort_keys=True) == json.dumps(new, sort_keys=True)
    except (RuntimeError, OSError, ValueError, AttributeError, TypeError, KeyError):
        return False        # a file that is new, gone or unreadable is no copy, and gets a review


def made_again(repo: str, base: str, head: str, skeleton: str, commit: str) -> bool:
    """6 of 12 sync PRs held this per-project merge, so a byte-only judge held them for ever."""
    try:
        old, new = (git(repo, "show", f"{ref}:{SETTINGS}") for ref in (base, head))
    except (RuntimeError, OSError):
        return False
    return same_merge(skeleton, commit, old, new)


def copy_of(old: dict[str, str], new: dict[str, str], at_base: dict[str, str],
            skeleton: str = SKELETON, remade=None) -> tuple[str, str]:
    """(the skeleton's commit or "", why) for the maps of the fork point, the head and the base's tip.
    remade(commit): is settings.json the updater's merge? Without it that file is one like any other."""
    changed = sorted(p for p in set(old) | set(new) if old.get(p) != new.get(p))
    if not changed:
        return "", "the PR changes no file"
    merged = remade is not None and SETTINGS in changed
    if remade is not None:
        changed = [p for p in changed if p != SETTINGS]
    lost = [p for p in changed if is_edited(at_base, p, skeleton)]
    if lost:
        return "", (f"it overwrites {len(lost)} file(s) edited on the base that the skeleton never held: "
                    + ", ".join(lost[:5]))
    # MAX_COMMITS reaches back before a file existed, so a plain deletion matched an old commit.
    today = blobs_at(skeleton, main_ref(skeleton))
    deleted = [p for p in changed if p not in new and (ROAD[1] if p == ROAD[0] else p) in today]
    if deleted:
        return "", f"it deletes {len(deleted)} file(s) that kipi-system still has: " + ", ".join(deleted[:5])
    best = None
    for c in git(skeleton, "rev-list", "--first-parent", f"--max-count={MAX_COMMITS}", main_ref(skeleton)).split():
        at = blobs_at(skeleton, c)
        off = [p for p in changed if new.get(p) != at.get(ROAD[1] if p == ROAD[0] else p)]
        if not off and merged and not remade(c):
            best = [SETTINGS + " (it is not the updater's merge of the project's own file)"]
            continue        # the reason to give: no commit can come closer than this one file
        if not off:
            return c, (f"{len(changed)} file(s) identical to kipi-system main {c[:12]}"
                       + (f", and {SETTINGS} is the updater's merge" if merged else ""))
        if best is None or len(off) < len(best):
            best = off
    return "", f"{len(best or changed)} file(s) are not the skeleton's: " + ", ".join((best or changed)[:5])


def carry_ok(repo: str, base: str, head: str, skeleton: str = SKELETON) -> tuple[bool, str]:
    fork = git(repo, "merge-base", base, head).strip()
    commit, why = copy_of(blobs_at(repo, fork), blobs_at(repo, head), blobs_at(repo, base), skeleton,
                          functools.partial(made_again, repo, base, head, skeleton))
    return bool(commit), why


def approved(records: str) -> int:
    count = 0
    for p in glob.glob(os.path.join(records, "*.verdict.json")):
        try:
            with open(p, encoding="utf-8") as fh:
                count += "is the updater's merge" in str(json.load(fh).get("light_reason"))
        except (OSError, ValueError, AttributeError):
            continue        # one torn record is not a count of zero for the others
    return count


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("edited", "carry-ok", "approved"))
    ap.add_argument("--repo")
    ap.add_argument("--base")
    ap.add_argument("--records", default=os.path.expanduser("~/.config/kipi/pr-reviews"))
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--skeleton", default=SKELETON)
    a = ap.parse_args(argv)
    if a.cmd == "approved":
        n = approved(a.records)
        print(f"{n} sync PR(s) approved with a remade settings.json")
        return 0 if n else 1
    if not a.repo or not a.base:
        ap.error("--repo and --base are required")
    try:
        if a.cmd == "edited":
            paths = [p for p in sys.stdin.buffer.read().decode("utf-8", "surrogateescape").split("\0") if p]
            for p in edited(a.repo, a.base, paths, a.skeleton):
                sys.stdout.buffer.write(p.encode("utf-8", "surrogateescape") + b"\0")
            return 0
        ok, why = carry_ok(a.repo, a.base, a.head, a.skeleton)
        print(why)
        return 0 if ok else 1
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        print(f"skeleton_bytes: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
