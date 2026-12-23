#!/usr/bin/env python3
"""Remove finished agent worktrees, and alarm when the disk is low (ASK-2882).

THE SCAR, 2026-10-22 about 14:20 PT. The Data volume reached 0 bytes free. Every
shell, agent and launchd write failed with ENOSPC. ~/projects/_wt held 14 GB:
about 35 consulting worktrees at ~390 MB each, most for PRs merged days before.
Agents create worktrees and nothing ever removed them.

WHAT "FINISHED" MEANS. A worktree is removed only when ALL of these hold:
  - it is a linked worktree git lists for a repo under repo_homes, or a lost
    folder git no longer lists (candidates()), never a primary checkout;
  - it is not locked (`git worktree lock`), and for a review tree no live
    pr-review-agent.sh run holds its `<tree>.lock`;
  - no process works in it or holds a file in it open;
  - it was not cut in the last `min_idle_hours`, and nothing in it was written for
    the shorter of `min_idle_hours` and `salvage_idle_hours`. This wait stands in
    front of every removal, a merged PR's and a closed ticket's too;
  - its HEAD is already on origin's default branch, OR a GitHub PR for its
    branch or HEAD is merged or closed and no PR for it is open. A review tree
    (review-trees/<owner>_<repo>__pr-<N>) is matched by the N in its name;
  - THE PROOF holds: every byte on its disk is held elsewhere (see "The proof").
Anything else is kept, and the log says why. A PR lookup that FAILED keeps the
tree as "PR lookup failed" and is counted in the summary line, never read as
"no PR found" (ASK-4390).

NEVER rm. Removal is `git worktree remove`, and no branch is ever deleted. --force is
used only when git calls the tree dirty, and only after the proof has saved what
is dirty and read the tree again unchanged. A review tree is also CLAIMED through
pr-review-agent.sh's own lock protocol before it is removed (_claim_review_tree).
If the open-file census cannot be taken (lsof fails), nothing is removed that run.

SALVAGE (ASK-6174) is off unless the config names `salvage_dir`. A tree kept ONLY
because it is dirty, or because it is unmerged with no PR, goes too once nothing in
it was written for `salvage_idle_hours`, no PR for it is open, it is not locked or in
use, and it matches no `salvage_exclude` glob. Its commits go to
refs/kipi-salvage/<name> and a verified bundle on a second volume, and every file held
nowhere else goes to an archive read back by bytes. A save is never deleted here.
When salvage_dir fails a 15s write probe (TCC under launchd, ASK-6433) or is not
mounted, saves go to `salvage_fallback_dir` on the internal disk. The one stop on a
save is the fleet's disk floor, `refuse_worktree_below_gb`: a save that would pass it
is refused, and one line gives the numbers. "Held elsewhere" means GitHub serves the
commit when asked; a ref or an address on this machine proves nothing. To restore:
`git worktree add <path> <commit>` (fetch the bundle first when there is one), remove
what the row lists as deleted and each folder that leaves empty, then
`python3 -c "import sys, tarfile; t = tarfile.open(sys.argv[1]);
t.extraction_filter = lambda m, _: m; t.extractall(sys.argv[2])" <files_tar> <path>`
(macOS tar drops `._` files, and `python3 -m tarfile` stops at the absolute link in
every venv). Empty folders and macOS resource forks are not saved. The probe
writes and removes one file even in a dry run, so the dry run reports the
same target --apply would use.

Dry run by default. `--apply` removes. The daily job (com.kipi.worktree-reaper)
runs with --apply. After the pass, free space under `alarm_below_gb` prints one
ALARM line and the kept list to the log. It files no ticket (ASK-7790 ruling).
"""
from __future__ import annotations

import argparse
import calendar
import fcntl
import fnmatch
import glob
import hashlib
import importlib.util
import json
import os
import plistlib
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(HERE, "..", "worktree-reaper.json")
# RUN LITTER (ASK-7128). State a finished run wrote INTO the checkout instead of
# under ~/.config/kipi or ~/.local/state/kipi, which `separate-worktrees.md`
# forbids. Measured 2026-12-15 ~02:30Z: the reaper removed 1 tree and kept 40,
# 24 of them as DIRTY (some from 2026-11-10), and nearly every one of those 24
# held only these paths. A merged run therefore left a tree that read as dirty
# forever, and the disk floor alert kept coming back (ASK-7043/7045/7055).
#
# These globs are fnmatch'd against each changed path RELATIVE to the tree root,
# so `*` crosses `/` on purpose: `.active-case` sits at the root of a
# q-investigate tree and one level down in a tree of the repo that contains it.
# The list is deliberately the measured census and nothing wider: a glob here is
# a licence to remove a tree with --force, so a pattern that could ever name
# work (a `.py`, a test, a case file) does not belong in it.
#
# NOT LITTER, and the first round of this PR had it wrong (PR #1220 finding 1):
# `q-system/output/rca/rca-*-round-cap-*.md`. An RCA is the only record of why
# three rounds failed, and `.gitignore` lines 39-46 exist to un-ignore
# `q-system/output/rca/*.md` precisely because the `output/**` rule once meant
# "no RCA ever reached git and a lost checkout lost every postmortem". Calling it
# litter force-removed the tree and skipped salvage, which destroys the one file
# the ignore-negation was written to keep. An RCA-only tree now reads DIRTY: kept,
# or salvaged into a bundle, both of which preserve the document.
LITTER_PATHS = [
    "q-system/memory/.sycophancy-monthly-stamp",
    ".active-case", "*/.active-case",
    "memory/investigation-state.md", "*/memory/investigation-state.md",
    ".sana-blocked-capability", ".sana-blocked-capability.probe",
    ".sana-needs-scope", ".codex-blocked-capability",
    ".pr-body*.md", ".fetch-issue.py",
]
DEFAULTS = {"repo_homes": [], "lost_homes": [], "pinned": [],
            "launch_agents": "~/Library/LaunchAgents",
            "min_idle_hours": 6, "alarm_below_gb": 10,
            "refuse_worktree_below_gb": 5, "litter_paths": LITTER_PATHS,
            # ASK-7790: the alarm ticket points here for every kept tree by size.
            "kept_report": "~/.config/kipi/worktree-reaper-kept.txt",
            # ASK-7790: archived orphans, read by disk_janitor.py rule reaper-orphans.
            "orphan_manifest": "~/.config/kipi/worktree-orphans.jsonl",
            "lock_stale_days": 14}
LOOKUP_FAILED = "PR lookup failed"
COMMIT_LOOKUP_FAILED = "commit lookup failed"
PLISTS_UNREAD = "launchd plists could not be read"
JUST_CUT = "cut recently and not committed to yet"
# The census is one bounded walk, not a list of names agents happened to use.
# 23 patterns extended five times matched 26 of 97 trees (ASK-7790, 2026-12-22).
# It has no depth limit: a limit of six hid two repos under ~/projects and said
# nothing (PR 1503 review), and the whole walk takes seconds. A linked tree's .git
# file stops the descent there; a primary is entered because client repos sit
# inside consulting.
WALK_SKIP = {"node_modules", ".venv", "venv", "__pycache__", ".git"}
# pr-review-agent.sh review_tree_path: <state>/review-trees/<artifact_key>__pr-<N>.
REVIEW_TREE = re.compile(r"^(?P<key>.+)__pr-(?P<n>[0-9]+)$")
# acquire_wt_lock's mutex: ONE per review-trees directory, never unlinked.
REVIEW_MUTEX = ".tree-lock.mutex"
REVIEW_MUTEX_WAIT_S = 5      # acquire_wt_lock's own deadline for the same flock
EMPTY_LOCK_GRACE_S = 5       # an empty .lock is a claim mid-create only this long
LOCK_HELD = "a review run holds its lock"
DIRTY = "has uncommitted or untracked files"
NO_PR = "not merged and no PR found"
# ASK-6174. Only these two keeps can be salvaged. Every other keep (open PR,
# locked, in use, lookup failed, recently touched) means the tree is live or
# its state is unknown, and saving a copy of live work does not make removing it safe.
#
# ASK-7790: a review tree detached at a head that is on no remote ref and not on
# GitHub was a keep with no exit at all. Its work is only in that tree, which is
# what a salvage bundle is for, so it is salvaged the same way.
DETACHED_LOCAL = "detached HEAD is on no remote ref and not on GitHub"
# The same for a branch: its PR is merged or closed, and the tree holds commits
# made after the last push. The branch keeps them on this disk only.
UNPUSHED = "has commits on no remote"
SALVAGEABLE = (DIRTY, NO_PR, DETACHED_LOCAL, UNPUSHED)
INNER_TREE = "another linked tree sits inside it"
INNER_REPO = "another git repo sits inside it"
UNFINISHED = "its git folder holds work git has not finished"
LOST_COMMIT = "only its own reflog names a commit"
NOWHERE = "nowhere to save it"
OTHER_RUN = "another reaper run is saving it"
TOUCHED = "touched "

# ---- Every keep has an exit, or it is reported (ASK-7790) ----
#
# Founder, 2026-12-21, verbatim: "I don't think any work tree anywhere should be
# untouched forever." Measured that day: 59 trees kept, 25 by a reason nothing
# ever ends (salvage excluded by config, nested repo, git cannot read it). This
# table names what ends each keep. A reason that matches no row has NO EXIT, and
# every such tree is listed with its size and age in the kept report, which is
# now written on every apply run, not only under the disk floor. An unknown
# reason fails toward reported, never toward silent.
# Held by test_worktree_reaper.py::test_every_keep_reason_has_an_exit_or_is_reported.
PR_CLOSER = "pr-owner.py / cap-ladder.py finish the PR"
KEEP_EXITS = (
    (TOUCHED, "idle wait ends"),
    ("a PR for it is open", PR_CLOSER),
    ("locked or in use", "the process ends"),
    ("a process is working in it", "the process ends"),
    (LOCK_HELD, "the review run ends"),
    ("review lock could not be taken", "next run retries"),
    (LOOKUP_FAILED, "next run retries the lookup"),
    (COMMIT_LOOKUP_FAILED, "next run retries the lookup"),
    (PLISTS_UNREAD, "next run retries"),
    (JUST_CUT, "idle wait ends"),
    ("process census failed", "next run retries"),
    ("check failed", "next run retries"),
    ("the tree changed during salvage", "next run salvages again"),
    ("locked by git worktree lock", "lock_stale_days ends it"),
    ("disk_janitor.py rule reaper-orphans deletes it", "disk_janitor.py rule reaper-orphans"),
    ("gone before it was read", "nothing: the tree no longer exists"),
    (INNER_TREE, "the inner tree goes first"),
    (NOWHERE, "next run retries, and this run exits 1"),
    (OTHER_RUN, "that run ends"),
    ("changed while it was read", "next run reads it again"),
)
# A lock with no end: `git worktree lock` names no owner and no expiry. Measured
# 2026-12-21: 4p-case-051-session locked since 2026-11-09 "for 2026-11-10 press
# call ... Sana unlocks after", and nobody did. Past lock_stale_days, with no
# process in the tree, the lock is released and the tree goes through salvage.
JANITOR_EXIT = "disk_janitor.py rule reaper-orphans deletes it"
ORPHAN = "orphaned"
NO_EXIT = "NO EXIT"
GONE = "gone before it was read: its owner removed it during this run"
LINKED_FROM = "a link in another checkout leads into it"
MOVED = "its repo moved and still lists it: `git worktree repair` there brings it back"


def keep_exit(why: str) -> str | None:
    """What ends this keep, or None when nothing does (the tree is reported)."""
    for marker, ends in KEEP_EXITS:
        if marker in why:
            return ends
    if re.match(r"^PR #[0-9]+ is open", why):
        return PR_CLOSER
    if why == "locked":
        return "lock_stale_days ends it"
    return None
# Appended to the reason of a tree whose only changes are run litter. Such a tree
# counts as finished. The litter is saved with everything else no remote holds.
LITTER_SUFFIX = "; only run litter"


def load_config(path: str | None = None) -> dict:
    path = path or os.environ.get("KIPI_WORKTREE_REAPER_CONFIG") or DEFAULT_CONFIG
    cfg = dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as fh:
            cfg.update({k: v for k, v in json.load(fh).items() if not k.startswith("_")})
    except (OSError, ValueError) as exc:
        print(f"worktree-reaper: config {path} unreadable ({exc}); using defaults",
              file=sys.stderr)
        cfg["_config_unread"] = path     # main() exits 1: the defaults name no repo at all
    return cfg


def free_gb(path: str = "/") -> float:
    return shutil.disk_usage(path).free / 2**30


def _real_history(env: dict | None = None) -> dict:
    """No graft file: it is the older way to make main look as if it held a commit."""
    return dict(os.environ if env is None else env, GIT_GRAFT_FILE=os.devnull)


def _git(cwd: str, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    # No replace refs: `git replace --graft` can make main look as if it held a commit.
    return subprocess.run(["git", "--no-replace-objects", "-C", cwd, *args],
                          capture_output=True, text=True, timeout=timeout, env=_real_history())


def _note_unread(unread: list[str] | None, path: str) -> None:
    """Record and print one unread repo folder, never twice."""
    if unread is None:
        return
    real = os.path.realpath(path)
    if real in unread:
        return
    unread.append(real)
    print(f"worktree-reaper: repo not read: {real}")


def candidates(cfg: dict, unread: list[str] | None = None,
               listed: set | None = None) -> list[str]:
    """Every linked tree git knows, plus the folders git has lost.

    ASK-7790: roots was a list of 23 names agents had used, extended five times,
    and it matched 26 of 97 trees. A name is not a fact about a tree. Git's own
    worktree list is. `unread` collects repos whose list failed, so the run can
    say the census is incomplete instead of reading it as "no trees". `listed` collects
    the trees a repo still lists.
    """
    found = set()
    repos = set()
    for home in cfg.get("repo_homes") or []:
        root = os.path.realpath(os.path.expanduser(home))
        # A home that is not there or cannot be read means the census is
        # partial. Say so, instead of letting zero trees look like a clean disk.
        if not os.path.isdir(root) or not os.access(root, os.R_OK | os.X_OK):
            if unread is not None:
                _note_unread(unread, root)
            else:
                print(f"worktree-reaper: repo not read: {root}")
            continue
        repos.update(_walk_homes(home, "dir", unread))
    for repo in sorted(repos):
        found.update(_repo_worktrees(repo, unread))
    if listed is not None:
        listed.update(found)
    for entry in cfg.get("lost_homes") or []:
        # lost_homes may name a glob: opencode's T folder is per-user.
        for home in glob.glob(os.path.expanduser(entry)):
            for wt in _walk_homes(home, "file", unread):
                if _lost_repo(wt, cfg) is not None:
                    found.add(wt)
    return sorted(found)


def _walk_homes(home: str, want: str, unread: list[str] | None = None) -> list[str]:
    """Folders under home with a `.git` directory (want "dir") or file ("file").

    One walk for both censuses. It enters a primary, because client repos sit
    inside consulting, and stops at a linked tree, because nothing of the
    reaper's lives inside one. Links are never followed. `unread`, when given,
    collects unreadable folders unless another user owns them. A folder that
    vanished is not a failed read.
    """
    found = []
    root = os.path.realpath(os.path.expanduser(home))
    if not os.path.isdir(root):
        return found

    def visit(path: str) -> None:
        try:
            st = os.lstat(os.path.join(path, ".git"))
        except OSError:
            st = None
        is_dir = st is not None and stat.S_ISDIR(st.st_mode)
        is_file = st is not None and stat.S_ISREG(st.st_mode)
        is_link = st is not None and stat.S_ISLNK(st.st_mode)
        if want == "dir" and is_dir:
            found.append(os.path.realpath(path))
        if want == "file" and is_file:
            found.append(os.path.realpath(path))
            return
        if is_file or is_link:
            return   # a linked tree or submodule: not the reaper's to enter
        try:
            entries = list(os.scandir(path))
        except FileNotFoundError:
            return
        except OSError:
            try:
                report = os.lstat(path).st_uid == os.getuid()
            except OSError:
                report = True
            if report:
                _note_unread(unread, path)
            return
        for entry in entries:
            if entry.name in WALK_SKIP:
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    visit(entry.path)
            except OSError:
                continue

    visit(root)
    return found


def _repo_worktrees(repo: str, unread: list[str] | None) -> list[str]:
    """Linked worktrees from one repo's own porcelain list, primary first removed.

    --git-dir is explicit because a broken .git otherwise lets git walk up and
    answer for a parent repo. A timeout or error is unread, never an empty list.
    """
    gitdir = os.path.join(repo, ".git")
    try:
        r = subprocess.run(
            ["git", "-C", repo, "--git-dir=" + gitdir, "worktree", "list", "--porcelain"],
            capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        r = None
    if r is None or r.returncode != 0:
        if unread is not None:
            _note_unread(unread, repo)
        else:
            print(f"worktree-reaper: repo not read: {repo}")
        return []
    paths = []
    for block in re.split(r"\n\s*\n", r.stdout.strip()):
        lines = block.splitlines()
        if lines and lines[0].startswith("worktree "):
            paths.append(os.path.realpath(lines[0][len("worktree "):]))
    return paths[1:]     # the first block is the primary checkout


def _lost_repo(wt: str, cfg: dict) -> str | None:
    """The fleet repo a linked tree's `.git` file points into, or None.

    Git may have dropped the tree from its list; the file still names the repo.
    Only `<repo>/.git/worktrees/<id>` counts. A submodule's
    `<repo>/.git/modules/<name>` is not a tree.
    """
    try:
        with open(os.path.join(wt, ".git"), encoding="utf-8", errors="replace") as fh:
            line = fh.readline().strip()
    except OSError:
        return None
    if not line.startswith("gitdir: "):
        return None
    gd = line[len("gitdir: "):].strip()
    gd = gd if os.path.isabs(gd) else os.path.join(wt, gd)
    gd = os.path.realpath(gd)
    marker = os.sep + ".git" + os.sep + "worktrees" + os.sep
    idx = gd.find(marker)
    if idx < 0:
        return None
    repo = os.path.realpath(gd[:idx])
    for home in cfg.get("repo_homes") or []:
        base = os.path.realpath(os.path.expanduser(home))
        if repo == base or repo.startswith(base + os.sep):
            return repo
    return None


def _folder_ids(paths) -> frozenset:
    """(device, inode) of every path and of every folder above it.

    macOS reads `Lanes/w` and `lanes/w` as one folder, and a comparison of text does
    not: git recorded one spelling, the process census the other, and a tree with a
    process in it read as free (PR #1505 round 3). A path that is gone still counts
    through the folders above it."""
    ids, done = set(), set()
    for start in paths:
        for path in (start, os.path.realpath(start)):
            while path not in done:
                done.add(path)
                try:
                    st = os.stat(path)
                    ids.add((st.st_dev, st.st_ino))
                except (OSError, ValueError):
                    pass
                path = os.path.dirname(path)
    return frozenset(ids)


def _folder_id(path: str) -> tuple | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def _pattern_pin(wt: str, cfg: dict) -> str | None:
    """The written pin that matches this tree or a folder above it, or None. The text
    match stays beside the identity match: each of them can only add a pin."""
    above = _folder_ids([wt])
    for pattern in cfg.get("pinned") or []:
        pat = os.path.expanduser(pattern)
        if (fnmatch.fnmatch(wt.lower(), os.path.realpath(pat).lower())
                or any(_folder_id(hit) in above for hit in glob.glob(pat))):
            return "pinned by a pattern"
    return None


def _plist_strings(node) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [t for k, v in node.items() for t in (*_plist_strings(k), *_plist_strings(v))]
    if isinstance(node, (list, tuple)):
        return [t for v in node for t in _plist_strings(v)]
    return []


def _plist_text(data: bytes) -> str:
    """Every string one plist holds, plus the real path of every path in them.

    A search of the raw bytes missed a binary plist, a path beside `&amp;` or
    `&quot;`, and a path that goes through a symlink (PR 1503 review). Raises
    ValueError when a binary plist cannot be parsed.
    """
    raw = "" if data.startswith(b"bplist") else data.decode("utf-8", errors="replace")
    try:
        strings = _plist_strings(plistlib.loads(data))
    except Exception as exc:   # plistlib raises many types on a broken file
        if not raw:
            raise ValueError(f"binary plist not parsed ({type(exc).__name__})") from exc
        strings = []
    strings.append(raw)
    home = os.path.expanduser("~")
    paths = set()
    for text in strings:
        full = re.sub(r"\$\{HOME\}|\$HOME\b|(?<![^\s\"'=:])~(?=/)", lambda _m: home, text)
        paths.update(re.findall(r"/[^\s\"'<>;:&|()]+", full))
        if full.startswith("/") and "\n" not in full:
            paths.add(full)    # a path with a space in it is one string
    return "\n".join(strings + sorted(os.path.realpath(p) for p in paths))


def read_plists(cfg: dict) -> tuple[str, list[str]]:
    """(text of every launch agent plist, the ones not read). A missing folder is no text.

    Any other read error is different: the file may name a live job checkout,
    so the caller keeps everything it cannot clear by pattern. The paths come
    back so the run can name them and go red: one 0-byte plist used to stop
    every removal while the run exited 0 (PR #1505 round 1, major).
    """
    folder = os.path.realpath(os.path.expanduser(
        cfg.get("launch_agents") or "~/Library/LaunchAgents"))
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return "", []
    except OSError:
        return "", [folder]
    chunks, bad = [], []
    for name in sorted(names):
        if not name.endswith(".plist"):
            continue
        try:
            with open(os.path.join(folder, name), "rb") as fh:
                chunks.append(_plist_text(fh.read()))
        except (OSError, ValueError):
            bad.append(os.path.join(folder, name))
    return "\n".join(chunks), bad


def _plist_folders(plists: str) -> frozenset:
    """The identity of every folder a plist names or names something inside of."""
    paths = set(re.findall(r"/[^\s\"'<>;:&|()]+", plists))
    paths.update(line for line in plists.splitlines() if line.startswith("/"))
    return _folder_ids(paths)


def pinned_why(wt: str, cfg: dict, plists: str, named: frozenset | None = None) -> str | None:
    """Why this tree is pinned, or None. A longer name sharing a prefix is not.

    A plist names the tree itself or a path inside it unless the next character
    carries the name on, so new-runner-2 does not pin new-runner. Any other
    character ends the name: pinning one tree too many only keeps it. `named` is
    _plist_folders(plists), which run() reads once for all trees.
    """
    real = os.path.realpath(wt)
    why = _pattern_pin(real, cfg)
    if why:
        return why
    if not plists:
        return None
    forms = [real]
    home = os.path.realpath(os.path.expanduser("~"))
    if real == home or real.startswith(home + os.sep):
        tail = real[len(home):]
        forms += ["$HOME" + tail, "${HOME}" + tail, "~" + tail]
    if (any(re.search(re.escape(form) + r"(?![\w.-])", plists) for form in forms)
            or _folder_id(real) in (_plist_folders(plists) if named is None else named)):
        return "a launchd plist names it"
    return None


def held_dirs() -> frozenset | None:
    """The identity of every folder a process works in or holds a file open under.
    None when the census fails. It used to read working directories only, so a tree
    whose log a process elsewhere was still writing read as free."""
    try:
        # launchd sets no locale. lsof then prints an accented letter as an escape code,
        # which is no folder's name, and the tree read as free.
        out = subprocess.run(["lsof", "-n", "-P", "-w", "-Fn"], capture_output=True,
                             encoding="utf-8", errors="replace", timeout=60,
                             env=dict(os.environ, LC_ALL="en_US.UTF-8"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    paths = {line[1:] for line in out.stdout.splitlines() if line.startswith("n/")}
    if out.returncode not in (0, 1) or not paths:
        return None
    return _folder_ids(paths)


def _in_use(wt: str, held: frozenset) -> bool:
    return _folder_id(wt) in held


def _idle_hours(gitdir: str, now: float) -> float:
    stamps = []
    for name in ("index", "HEAD", os.path.join("logs", "HEAD")):
        try:
            stamps.append(os.path.getmtime(os.path.join(gitdir, name)))
        except OSError:
            pass
    return (now - max(stamps)) / 3600 if stamps else float("inf")


def _stale_lock_days(gitdir: str, cfg: dict, now: float) -> float | None:
    """Age in days of a `git worktree lock` older than lock_stale_days, else None."""
    try:
        age = (now - os.path.getmtime(os.path.join(gitdir, "locked"))) / 86400
    except OSError:
        return None
    return age if age >= cfg.get("lock_stale_days", 14) else None


def _orphan_gitdir(wt: str) -> str | None:
    """The git dir a tree's .git file names, when that dir no longer exists.
    Such a tree is invisible to git: `git worktree remove` cannot reach it."""
    try:
        with open(os.path.join(wt, ".git"), encoding="utf-8", errors="replace") as fh:
            line = fh.readline().strip()
    except OSError:
        return None
    if not line.startswith("gitdir: "):
        return None
    gd = line[len("gitdir: "):].strip()
    gd = gd if os.path.isabs(gd) else os.path.join(wt, gd)
    return None if os.path.exists(gd) else gd


def _locked(gitdir: str) -> bool:
    return os.path.exists(os.path.join(gitdir, "locked"))


def _is_review_tree(wt: str) -> bool:
    return os.path.basename(os.path.dirname(wt)) == "review-trees"


def _lock_holder(lock: str) -> tuple[bool, str]:
    """(live?, text) for a review tree's `<tree>.lock`.

    acquire_wt_lock writes the run's PID there. release_wt_lock deletes it on a
    clean exit, but a killed run leaves it: 114 named a dead PID on 2026-11-10.
    So only a live holder counts, decided the way that script's proven_dead()
    decides it. An unreadable lock counts as live. An EMPTY one is a claim
    mid-create, live for EMPTY_LOCK_GRACE_S only: acquire_wt_lock reclaims an
    empty lock after 0.2 s, and one that stayed live forever pinned a merged
    tree under a false reason (PR #731 round 1, finding 2)."""
    try:
        with open(lock, encoding="ascii", errors="replace") as fh:
            text = fh.read().strip()
        age = time.time() - os.path.getmtime(lock)
    except FileNotFoundError:
        return False, ""
    except OSError:
        return True, ""
    if text == "":
        return age < EMPTY_LOCK_GRACE_S, text
    try:
        pid = int(text)
    except ValueError:
        return False, text
    if pid <= 0:
        return False, text
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, OverflowError):
        return False, text
    except PermissionError:
        return True, text
    return True, text


def _review_lock_held(wt: str) -> bool:
    """Cheap pre-filter at verdict time. The claim below is the real check."""
    return _is_review_tree(wt) and _lock_holder(wt + ".lock")[0]


def _claim_review_tree(wt: str) -> tuple[str | None, str]:
    """Claim a review tree for this process by acquire_wt_lock's protocol, so a
    review cannot take it between the last check and `git worktree remove`.

    PR #731 round 1, finding 1: reading the lock outside the claim mutex left that
    window open, and a review that claimed in it lost its tree mid-run. Same steps
    as acquire_wt_lock: an flock on the directory's one mutex file (never
    unlinked), the holder read INSIDE it, and the PID written by link() so the
    file is never seen empty. The flock is dropped right after the claim, not held
    through the remove: it covers EVERY tree in the directory, and a review that
    waits on it over REVIEW_MUTEX_WAIT_S reads "ownership unknown" and stops, so
    holding it through a multi-second remove would stop unrelated reviews. The PID
    claim is what turns a late review away (acquire_wt_lock returns 2, busy).
    Returns (lock path, "") when claimed, else (None, why)."""
    lock = wt + ".lock"
    me = str(os.getpid())
    try:
        fd = os.open(os.path.join(os.path.dirname(wt), REVIEW_MUTEX),
                     os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    except OSError as exc:
        return None, f"review lock could not be taken ({exc.strerror})"
    try:
        deadline = time.monotonic() + REVIEW_MUTEX_WAIT_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    return None, "review lock could not be taken (mutex busy)"
                time.sleep(0.02)
        live, text = _lock_holder(lock)
        if live:
            return (lock, "") if text == me else (None, LOCK_HELD)
        tmp = f"{lock}.{me}.tmp"
        try:
            try:
                os.unlink(lock)
            except FileNotFoundError:
                pass
            with open(tmp, "w", encoding="ascii") as fh:
                fh.write(me)
            os.link(tmp, lock)
        except OSError as exc:
            return None, f"review lock could not be taken ({exc.strerror})"
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return lock, ""
    finally:
        os.close(fd)   # drops the flock; the mutex file itself stays


def _release_review_claim(lock: str | None) -> None:
    """Give the claim back, only while it still names this process."""
    if not lock:
        return
    try:
        with open(lock, encoding="ascii", errors="replace") as fh:
            if fh.read().strip() != str(os.getpid()):
                return
        os.unlink(lock)
    except OSError:
        pass


# The whole address, from its first letter. A search for "github.com/" also matched a
# folder here, ~/src/github.com/acme/widget, and a mirror behind localhost.
GITHUB_URL = re.compile(
    r"(?:(?:https?|ssh|git)://(?:[^/@]*@)?(?:www\.|ssh\.)?github\.com(?::[0-9]+)?/"
    r"|(?:[^/@:]+@)?github\.com:/?)([^/]+/[^/]+?)(?:\.git)?/?", re.IGNORECASE)


def _slug(url: str) -> str | None:
    m = GITHUB_URL.fullmatch(url.strip())
    return m.group(1) if m else None


def _artifact_key(slug: str) -> str:
    """repo-slug-lib.sh artifact_key's stem: `/` -> `_`, then [^A-Za-z0-9._-] -> `_`."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", slug.replace("/", "_"))


class Repo:
    """Per-repository facts, looked up once per run, not once per worktree."""

    def __init__(self, common_dir: str):
        self.common_dir = common_dir
        self.primary = os.path.dirname(common_dir.rstrip(os.sep))
        self._default = None
        self._slug = ""
        self._prs: list[dict] | None = None
        self._looked_up = False
        self._held: set | None = None
        self._on_github: dict = {}

    def elsewhere(self, *commits: str) -> list[str]:
        """The commits held OFF this machine: the default branch, and each of `commits`
        that GitHub serves. Every question of the kind "is it held elsewhere" asks this.

        SCAR, 2026-12-23. First the questions said --remotes, and a repo cloned from a
        folder proved itself. Then they read the remote's address, and `remote set-url`
        after such a clone passed too. A ref and an address are what this machine says.
        Only GitHub's own answer about the commit counts. "Not found", which it also says
        for a repo we may not see, means the work is saved; no answer raises Keep."""
        base = self.default_ref()
        found = [_git_bytes(self.primary, "rev-parse", base).decode().strip()] if base else []
        for sha in commits:
            if found and _git(self.primary, "merge-base", "--is-ancestor", sha, found[0]).returncode == 0:
                continue
            if self.served(sha):
                found.append(sha)
        return found

    def served(self, sha: str) -> bool:
        """on_github(), where no answer keeps the tree."""
        told = self.on_github(sha)
        if told is None:
            raise Keep(COMMIT_LOOKUP_FAILED)
        return told

    def held(self) -> set:
        """The id of every object the default branch reaches. Read once per run."""
        if self._held is None:
            base = self.default_ref()
            self._held = {bytes.fromhex(i) for i in _git_bytes(
                self.primary, "rev-list", "--objects", "--no-object-names", base)
                .decode().split()} if base else set()
        return self._held

    def default_ref(self) -> str | None:
        """origin's default branch when GitHub serves the commit it is at, else None."""
        if self._default is None:
            # NO FETCH. The first live dry run fetched every repo and one fetch
            # wrote a 2.2 GB pack while the disk had 2 GB free (2026-10-23).
            # A stale origin ref only keeps more trees; the PR lookup covers merges.
            r = _git(self.primary, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
            ref = r.stdout.strip() if r.returncode == 0 else ""
            tip = ""
            for guess in ([ref] if ref else ["origin/main", "origin/master"]):
                tip = _git(self.primary, "rev-parse", "--verify", "-q", guess).stdout.strip()
                if tip:
                    ref = guess
                    break
            self._default = ref if tip and self.served(tip) else ""
        return self._default or None

    def slug(self) -> str | None:
        if self._slug == "":
            # The configured URL, not `remote get-url`: get-url applies insteadOf
            # rewrites, and the slug must name the GitHub repo either way.
            r = _git(self.primary, "config", "--get", "remote.origin.url")
            self._slug = (_slug(r.stdout) if r.returncode == 0 else None) or None
        return self._slug

    def prs(self) -> list[dict] | None:
        """Every PR of this repo, [] when it has no GitHub remote, and None when the
        lookup FAILED. ASK-4390: this used to return [] on a gh error too, so the
        GitHub outage of 2026-11-10 (TLS handshake timeout) read as "no PR found"
        for 27 trees. A failure that looks like an answer cannot be seen."""
        if not self._looked_up:
            self._looked_up = True
            slug = self.slug()
            if not slug:
                self._prs = []
                return self._prs
            why = ""
            try:
                prs, why = self._list_prs(slug, "all")
                if not why and len(prs) >= PRS_MAX:
                    # gh cut the list, newest first. An open PR older than all of these
                    # would read as "no PR found".
                    more, why = self._list_prs(slug, "open")
                    known = {p.get("number") for p in prs}
                    prs += [p for p in more if p.get("number") not in known]
                if not why:
                    self._prs = prs
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                why = f"{type(exc).__name__}: {exc}"
            if self._prs is None:
                print(f"worktree-reaper: {LOOKUP_FAILED} for {slug} ({why}); "
                      f"its unmerged trees are kept")
        return self._prs

    @staticmethod
    def _list_prs(slug: str, state: str) -> tuple[list[dict], str]:
        out = subprocess.run(
            ["gh", "pr", "list", "-R", slug, "--state", state, "--limit", str(PRS_MAX),
             "--json", "number,state,headRefName,headRefOid,createdAt"],
            capture_output=True, text=True, timeout=120)
        if out.returncode != 0:
            lines = (out.stderr or out.stdout).strip().splitlines()
            return [], f"gh exit {out.returncode}: {lines[0] if lines else 'no output'}"
        prs = json.loads(out.stdout or "[]")
        return (prs, "") if isinstance(prs, list) else ([], "gh output is not a list")

    def on_github(self, sha: str) -> bool | None:
        """GitHub serves this commit (True), says it has none (False), or the
        lookup failed (None). PR #731 round 2, finding 1: _wt_bail deletes
        refs/remotes/pr/<N> and leaves the tree, so the remote-ref check alone kept
        such a tree forever while its HEAD, a PR head, sat on GitHub."""
        if sha not in self._on_github:
            self._on_github[sha] = self._ask_github(sha)
        return self._on_github[sha]

    def _ask_github(self, sha: str) -> bool | None:
        slug = self.slug()
        if not slug:
            return False
        try:
            out = subprocess.run(["gh", "api", f"repos/{slug}/commits/{sha}", "--jq", ".sha"],
                                 capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if out.returncode == 0:
            return True if out.stdout.strip() == sha else None
        # 404: no such repo or commit. 422: "No commit found for SHA". Anything
        # else (TLS, auth, rate limit) is a failed lookup, not an answer.
        err = out.stderr or ""
        return False if ("HTTP 404" in err or "HTTP 422" in err) else None

    def review_pr(self, wt: str) -> int | None:
        """N for review-trees/<key>__pr-<N> when <key> is THIS repo's key, else None.
        Detached at the head it reviewed, such a tree matches no PR by headRefOid
        after a later push, and by branch never (ASK-4390: 8 trees, 0.43 GB)."""
        m = REVIEW_TREE.match(os.path.basename(wt)) if _is_review_tree(wt) else None
        slug = self.slug()
        if not m or not slug or m.group("key") != _artifact_key(slug):
            return None
        return int(m.group("n"))


def _tree_prs(wt: str, repo: Repo, head: str) -> list[dict] | None:
    """The PRs that belong to this tree, or None when the lookup failed."""
    prs = repo.prs()
    if prs is None:
        return None
    n = repo.review_pr(wt)
    if n is not None:
        return [p for p in prs if p.get("number") == n]
    b = _git(wt, "symbolic-ref", "--short", "-q", "HEAD")
    branch = b.stdout.strip() if b.returncode == 0 else ""
    return [p for p in prs
            if p.get("headRefOid") == head or (branch and p.get("headRefName") == branch)]


def _open_for(pr: dict, now: float) -> str:
    """", open 5.2d" from the PR's createdAt, or "" when gh gave none. ASK-7790:
    17 trees sat behind open PRs with no age shown, so a PR stalled for days
    looked the same as one opened an hour ago."""
    stamp = pr.get("createdAt") or ""
    try:
        made = calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))
    except (ValueError, OverflowError):
        return ""
    return f", open {max(0.0, (now - made) / 86400):.1f}d"


def _status_paths(out: str) -> list[str] | None:
    """Every path `git status --porcelain` named, or None when one cannot be read
    plainly. A path with a byte outside printable ASCII comes back quoted and
    C-escaped (core.quotePath), and unquoting it wrong would compare the wrong
    name against the litter globs, so a quoted line fails CLOSED: the caller then
    reads the tree as dirty and keeps it, which is the safe answer."""
    paths = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        rest = line[3:]
        # A rename is `R  old -> new`; the new name is the one on disk.
        name = rest.split(" -> ")[-1] if " -> " in rest else rest
        if name.startswith('"'):
            return None
        paths.append(name)
    return paths


def _all_litter(paths: list[str], cfg: dict) -> bool:
    """Every path is run litter, and there is at least one. An empty litter_paths
    (or an empty change set) is False, so the reaper behaves exactly as before."""
    pats = cfg.get("litter_paths") or []
    if not paths or not pats:
        return False
    return all(any(fnmatch.fnmatch(p, g) for g in pats) for p in paths)


def _litter_only(wt: str, out: str, cfg: dict) -> bool:
    if not cfg.get("litter_paths"):
        return False
    paths = _status_paths(out)
    if paths is None:
        return False
    if any(p.endswith("/") for p in paths):
        # git collapses a WHOLLY untracked directory to one `dir/` line, and the
        # litter globs name files, so a tree whose only change is an untracked
        # `q-system/memory/.sycophancy-monthly-stamp` reads as `q-system/` and
        # matches nothing. Ask again for every file under it. Only reached on an
        # already-dirty tree, so the cheap collapsed call stays the common path.
        r = _git(wt, "--no-optional-locks", "status", "--porcelain", "-uall")
        if r.returncode != 0:
            return False
        paths = _status_paths(r.stdout)
        if paths is None or any(p.endswith("/") for p in paths):
            return False   # an empty directory git still reports: not a litter file
    return _all_litter(paths, cfg)


# A reflog line that records a commit made in this tree. A checkout, a reset, a
# pull or a fast-forward moves HEAD and makes nothing.
OWN_COMMIT = re.compile(r"\t(commit\b|cherry-pick|revert|am:|rebase \(pick\)|merge .*: Merge made)")


def _just_cut(gitdir: str, cfg: dict, now: float) -> bool:
    """A lane made less than min_idle_hours ago with no commit of its own.

    It sits exactly on the default branch, so "already on main" would remove it
    in its first minute. The commondir file is written when git cuts the tree;
    its own logs/HEAD has no commit line until the lane commits. Counting lines
    lost the lane that fast-forwarded to a newer main (PR 1503 review).
    """
    try:
        age = (now - os.path.getmtime(os.path.join(gitdir, "commondir"))) / 3600
    except OSError:
        return False
    if age >= cfg.get("min_idle_hours", 6):
        return False
    try:
        with open(os.path.join(gitdir, "logs", "HEAD"), encoding="utf-8",
                  errors="replace") as fh:
            return not any(OWN_COMMIT.search(line) for line in fh)
    except OSError:
        return True


def _not_a_tree(wt: str) -> str:
    """"" when wt's own `.git` is a file, else why it is no linked tree.

    Asked before any git call: with no `.git` here git walks up and answers for
    the repo AROUND the folder. A half-removed tree under .claude/worktrees read
    as its own primary, and a salvage of it bundled the primary's uncommitted
    edits on every run (PR 1503 review)."""
    dot = os.path.join(wt, ".git")
    if os.path.isdir(dot):
        return "git cannot read it: another repo's own checkout is where git lists a tree"
    if not os.path.isfile(dot):
        return "git cannot read it: its .git file is gone and the folder is still here"
    return ""


def _listed_at(wt: str, gitdir: str) -> str:
    """The other path git lists this tree at, or "". `cp -R` of a tree copies the
    `.git` file, so the copy answers as the original and `git worktree remove`
    fails on it at every run (PR 1503 review)."""
    try:
        with open(os.path.join(gitdir, "gitdir"), encoding="utf-8", errors="replace") as fh:
            line = fh.readline().strip()
    except OSError:
        return ""
    if not line:
        return ""
    other = os.path.dirname(os.path.realpath(os.path.join(gitdir, line)))
    try:
        same = os.path.samefile(other, wt)
    except OSError:
        same = False
    return "" if same else other


def verdict(wt: str, repos: dict, held: frozenset, cfg: dict, now: float) -> tuple[bool, str]:
    """(finished?, reason). Every keep names the check that kept it. A finished tree
    still has to pass Proof, which holds the idle wait and what it may lose."""
    bad = _not_a_tree(wt)
    if bad:
        return False, bad if os.path.lexists(wt) else GONE
    r = _git(wt, "rev-parse", "--absolute-git-dir", "--git-common-dir", "HEAD")
    if r.returncode != 0:
        # ASK-7790, measured 2026-12-21: all 9 "git cannot read it" NO EXIT lines
        # of that day were trees their owner (pr-review-agent.sh's own
        # `git worktree remove --force`, or the agent that cut them) deleted
        # between candidates() and this read. A folder that is
        # gone: it is no keep and needs no exit. Only a folder that no longer
        # exists at all (PR #1403 review round 1, major: an owner killed after
        # unlinking .git leaves files on disk, and that remainder stays reported).
        if not os.path.lexists(wt):
            return False, GONE
        bad = _not_a_tree(wt)
        if bad:
            return False, bad
        gd = _orphan_gitdir(wt)
        if gd:
            return False, f"{ORPHAN}: its git dir {gd} is gone"
        said = (r.stderr or "").strip().splitlines()
        return False, f"git cannot read it: {said[0] if said else 'git printed nothing'}"
    gitdir, common, head = r.stdout.splitlines()[:3]
    common = os.path.realpath(os.path.join(wt, common))
    other = _listed_at(wt, gitdir)
    if other:
        return False, f"a copy or a moved tree: git lists it at {other}"
    # Status runs without optional locks: a plain `git status` rewrites the index,
    # and every tree then read as touched seconds ago (dry run 2026-10-23: 50 trees).
    # Both flags are explicit: a repo may set status.showUntrackedFiles=no.
    st = _git(wt, "--no-optional-locks", "status", "--porcelain",
              "--untracked-files=normal", "--ignore-submodules=none")
    litter = False
    if st.returncode != 0:
        return False, DIRTY
    if st.stdout.strip():
        # ASK-7128: a tree holding ONLY run litter is treated as clean from here
        # on. Litter clears this gate and decides nothing else: the merged / PR
        # checks below are unchanged, so an unmerged litter-only tree is still
        # kept (or salvaged) exactly as before.
        if not _litter_only(wt, st.stdout, cfg):
            return False, DIRTY
        litter = True
    if _locked(gitdir) and _stale_lock_days(gitdir, cfg, now) is None:
        return False, "locked"
    if _review_lock_held(wt):
        return False, LOCK_HELD
    if _in_use(wt, held):
        return False, "a process is working in it"
    repo = repos.setdefault(common, Repo(common))
    unsure = ""
    try:
        ref = repo.default_ref()
    except Keep as exc:
        ref, unsure = None, str(exc)
    tail = LITTER_SUFFIX if litter else ""
    if ref and _git(wt, "merge-base", "--is-ancestor", head, ref).returncode == 0:
        return True, f"already on {ref}{tail}"
    mine = _tree_prs(wt, repo, head)
    if mine is None:
        return False, LOOKUP_FAILED
    if unsure:
        return False, unsure
    n = repo.review_pr(wt)
    if not mine:
        return False, NO_PR
    open_ = [p for p in mine if p.get("state") == "OPEN"]
    if open_:
        return False, f"PR #{open_[0].get('number')} is open{_open_for(open_[0], now)}"
    # Every tree, not only a review tree: a merged PR says nothing about commits
    # made in the tree after its last push.
    on_gh = repo.on_github(head)
    if on_gh is None:
        return False, COMMIT_LOOKUP_FAILED
    if not on_gh:
        return False, DETACHED_LOCAL if n is not None else UNPUSHED
    p = mine[0]
    return True, f"PR #{p.get('number')} {str(p.get('state')).lower()}{tail}"


def _common_dir(wt: str) -> str:
    r = _git(wt, "rev-parse", "--git-common-dir")
    return os.path.realpath(os.path.join(wt, r.stdout.strip()))


def remove(wt: str, force: bool = False) -> tuple[bool, str]:
    r = _git(wt, "rev-parse", "--git-common-dir")
    primary = os.path.dirname(os.path.realpath(os.path.join(wt, r.stdout.strip())))
    # --force only from save_and_remove, for a tree git calls dirty, after what is
    # dirty was saved and the tree was read again unchanged.
    args = ["worktree", "remove", *(["--force"] if force else []), wt]
    out = _git(primary, *args)
    return out.returncode == 0, (out.stderr or out.stdout).strip()


# ---- Salvage: save a dirty or unpushed tree's work, then remove it (ASK-6174) ----
#
# SCAR, 2026-12-01 to 12-04. This reaper kept every dirty tree forever. A one-time
# script swept them on 12-01 (salvage, then remove, 3.6 GB), and three days later
# 13 dirty consulting trees held 5.5 GB again and the disk was under the 5 GB floor.
# A cleanup of a class that refills daily is only done when something repeats it,
# so the 12-01 rule lives here now, in the job that already runs daily.
#
# THE SAVE has two parts, and `git bundle verify` and a read-back by bytes must pass
# before anything is removed. Commits: refs/kipi-salvage/<name> in the repo and a git
# bundle on a SECOND volume. Files no remote holds: tree__<path>-<hash>.tar.gz beside it.
# One row in salvage.jsonl names both, and the tracked files that were deleted.
# Restore: `git worktree add <path> <commit>`, or from the bundle first
# `git fetch <bundle> 'refs/kipi-salvage/*:refs/kipi-salvage/*'`. Then the files: the
# command is in this file's header.
SALVAGE_REF = "refs/kipi-salvage/"
SALVAGE_LOG = "salvage.jsonl"
# SCAR, 2026-12-04 (ASK-6433). Under launchd, every `git bundle create` into
# /Volumes/Storage sat in open() at 0% CPU until the 600s timeout: macOS privacy
# control (TCC) holds a launchd job's writes to an external volume, while the
# same write from a shell takes under 1s. A TCC block waits, it never fails. So
# one child process probes the folder with a short timeout, once per run, before
# any bundle is written there, and a refused probe sends bundles to
# salvage_fallback_dir on the internal disk. The probe runs every night, so a
# later TCC grant moves the bundles back to Storage with no config change.
PROBE_NAME = ".kipi-reaper-probe"
PROBE_TIMEOUT_S = 15
_PROBE_SRC = ("import os, sys\n"
              "p = os.path.join(sys.argv[1], sys.argv[2])\n"
              "fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)\n"
              "os.write(fd, b'x'); os.fsync(fd); os.close(fd); os.unlink(p)\n")


def _device(path: str) -> int:
    return os.stat(path).st_dev


def _excluded(wt: str, primary: str, globs: list[str]) -> bool:
    pats = [os.path.realpath(os.path.expanduser(g)) for g in globs]
    return any(fnmatch.fnmatch(x, p) for p in pats for x in (wt, primary))


# ---- Ticket closed means the tree is finished (ASK-7790) ----
#
# Founder, 2026-12-21, verbatim: "Shouldn't they just close once the ticket is
# closed? Or get deleted once the ticket is closed?" The job never read ticket
# state, so a tree whose ticket was canceled, or closed without a merge, waited
# on idle clocks and PR state it could never satisfy. A tree named for a ticket
# (ask-NNNN in its folder name or branch) whose ticket is Done, Canceled or
# Duplicate, with no open PR, waits salvage_idle_hours and not min_idle_hours. It does
# not go at once: an agent can still be writing in it (PR #1505 round 3). A failed
# lookup is no answer and changes nothing.
TICKET_RE = re.compile(r"(?:^|[^a-z0-9])ask-?([0-9]{2,6})(?![0-9])", re.I)
CLOSED_TYPES = ("completed", "canceled")
TICKETS_QUERY = """
query($team: String!, $nums: [Float!]) {
  issues(first: 250, filter: { team: { key: { eq: $team } }, number: { in: $nums } }) {
    nodes { number state { type name } }
  }
}
"""


def ticket_num(wt: str) -> int | None:
    """The ticket number in the folder name, else in the branch name."""
    m = TICKET_RE.search(os.path.basename(wt))
    if not m:
        b = _git(wt, "symbolic-ref", "--short", "-q", "HEAD")
        m = TICKET_RE.search(b.stdout.strip()) if b.returncode == 0 else None
    return int(m.group(1)) if m else None


def ticket_states(team: str, nums: list[int]) -> dict | None:
    """{number: closed?} for the tickets Linear returned, or None when the lookup
    failed. Reads through linear-sync.py's graphql(), the fleet's one Linear
    reader, so auth stays in one place and no token is ever printed here."""
    if not nums:
        return {}
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "kipi_linear_sync_reaper", os.path.join(HERE, "linear-sync.py"))
        ls = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ls)
        out: dict = {}
        for i in range(0, len(nums), 200):
            data = ls.graphql(TICKETS_QUERY, {"team": team, "nums": nums[i:i + 200]})
            for n in (data.get("issues") or {}).get("nodes") or []:
                st = n.get("state") or {}
                out[int(n["number"])] = (st.get("type") in CLOSED_TYPES
                                         or st.get("name") == "Duplicate")
        return out
    except Exception as exc:   # any failure is "unknown", and unknown keeps the tree
        print(f"worktree-reaper: ticket lookup failed ({type(exc).__name__}); "
              f"ticket-closed trees wait for the next run")
        return None


def closed_tickets(cfg: dict, trees: list[str]) -> dict:
    """{tree: "ASK-N"} for each tree whose ticket is closed. Empty when the
    config names no ticket_team (every test fixture) or the lookup failed."""
    team = cfg.get("ticket_team")
    if not team:
        return {}
    nums = {wt: ticket_num(wt) for wt in trees}
    states = ticket_states(team, sorted({n for n in nums.values() if n}))
    if not states:
        return {}
    return {wt: f"{team}-{n}" for wt, n in nums.items() if n and states.get(n)}


def salvage_verdict(wt: str, why: str, repos: dict, held: frozenset, cfg: dict,
                    now: float) -> tuple[bool, str]:
    """(salvage?, reason) for a tree verdict() kept. Off unless cfg names salvage_dir."""
    if not cfg.get("salvage_dir") or why not in SALVAGEABLE:
        return False, why
    r = _git(wt, "rev-parse", "--absolute-git-dir", "--git-common-dir", "HEAD")
    if r.returncode != 0:
        return False, why
    gitdir, common, head = r.stdout.splitlines()[:3]
    common = os.path.realpath(os.path.join(wt, common))
    repo = repos.setdefault(common, Repo(common))
    if _excluded(wt, repo.primary, cfg.get("salvage_exclude", [])):
        return False, f"{why}; salvage excluded by config"
    if _locked(gitdir) and _stale_lock_days(gitdir, cfg, now) is None:
        # A `git worktree lock` names no owner and no end; lock_stale_days is
        # its end (ASK-7790), never read as "in use".
        return False, f"{why}; locked by git worktree lock"
    if _review_lock_held(wt) or _in_use(wt, held):
        return False, f"{why}; locked or in use"
    mine = _tree_prs(wt, repo, head)
    if mine is None:
        return False, LOOKUP_FAILED
    if any(p.get("state") == "OPEN" for p in mine):
        return False, f"{why}; a PR for it is open"
    return True, f"{why}; salvage"


def _probe_writable(dest: str, timeout: float | None = None) -> tuple[bool, str]:
    """Write and remove one file in dest from a CHILD process, so a write that
    blocks (TCC) is killed at the timeout instead of hanging this job."""
    timeout = PROBE_TIMEOUT_S if timeout is None else timeout
    t0 = time.monotonic()
    try:
        r = subprocess.run([sys.executable, "-c", _PROBE_SRC, dest, PROBE_NAME],
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, (f"probe write timed out after {timeout}s (under launchd this is "
                       f"macOS privacy control, TCC, on the external volume)")
    except OSError as exc:
        return False, f"probe could not start ({exc})"
    if r.returncode != 0:
        err = (r.stderr or "").strip().splitlines()
        return False, f"probe write failed ({err[-1][:160] if err else r.returncode})"
    return True, f"probe write ok in {time.monotonic() - t0:.1f}s"


def _probed(cfg: dict, dest: str) -> tuple[bool, str]:
    """The probe result for dest, measured once per run and logged once. run()
    clears the memo, so each nightly run measures again."""
    memo = cfg.setdefault("_probe", {})
    if dest not in memo:
        memo[dest] = _probe_writable(dest)
        ok, how = memo[dest]
        fb = _fallback(cfg)
        then = f"; bundles go to salvage_fallback_dir {fb}" if not ok and fb else (
            "; no salvage_fallback_dir, so no tree can be salvaged" if not ok else "")
        print(f"worktree-reaper: salvage_dir {dest} "
              f"{'writable' if ok else 'NOT writable'}: {how}{then}")
    return memo[dest]


# THE ARCHIVE'S NAME IS A CLIENT NAME, SO IT IS HELD AS A HASH (ASK-7012).
# This file is in a PUBLIC repo; the literal sat here as a substring check and was
# one of the tracked lines client-name-guard counted. The check is unchanged: a
# path is refused when any PROTECTED_ARCHIVE_LEN-char window of it, lowercased,
# hashes to the recorded digest. Same substring semantics as `name in path`.
PROTECTED_ARCHIVE_SHA256 = "eb04bcc1b8b816d9d2ce4ecf38520176d101e593b0a7085356424de007194064"
PROTECTED_ARCHIVE_LEN = 13


def _in_protected_archive(path: str) -> bool:
    low = (path or "").lower()
    n = PROTECTED_ARCHIVE_LEN
    return any(hashlib.sha256(low[i:i + n].encode()).hexdigest() == PROTECTED_ARCHIVE_SHA256
               for i in range(len(low) - n + 1))


def _storage_target(cfg: dict, wt: str) -> tuple[str | None, str]:
    """salvage_dir, or None and why. It must already exist (an unmounted volume
    is a missing path, never a folder we create on the internal disk), sit on a
    different device from the tree, and pass the write probe."""
    dest = os.path.realpath(os.path.expanduser(cfg["salvage_dir"]))
    if _in_protected_archive(dest):   # founder rule: that archive is never written
        return None, "salvage_dir is inside the protected archive"
    if not os.path.isdir(dest):
        return None, (f"salvage_dir {dest} does not exist (volume not mounted, or the "
                      f"folder is missing; it is never created here)")
    if _device(dest) == _device(wt):
        return None, f"salvage_dir {dest} is on the same disk as the tree"
    ok, how = _probed(cfg, dest)
    if not ok:
        return None, f"salvage_dir {dest}: {how}"
    return dest, ""


def _floor_gb(cfg: dict) -> float:
    """The fleet's one disk stop, read by the script that owns it (worktree-disk-floor.py)."""
    spec = importlib.util.spec_from_file_location(
        "worktree_disk_floor_for_reaper", os.path.join(HERE, "worktree-disk-floor.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.floor_of(cfg, types.SimpleNamespace(DEFAULTS=DEFAULTS))[0]


def _room(cfg: dict, writes: dict[str, float]) -> None:
    """Keep when writing these bytes (folder -> bytes) would leave a disk under the floor.

    The only stop on a save. Founder, 2026-12-22: no made-up resource limits. A cap of
    500 MB on the fallback, on one save, and 50 MB on a tree's files each stopped the
    cleaning when the disk needed it most. A save is smaller than the tree it lets go."""
    disks: dict = {}
    for folder, nbytes in writes.items():
        while not os.path.exists(folder):
            folder = os.path.dirname(folder)
        at, total = disks.get(_device(folder), (folder, 0))
        disks[_device(folder)] = (at, total + nbytes)
    floor = _floor_gb(cfg)
    for folder, nbytes in disks.values():
        free = free_gb(folder)
        if nbytes and free - nbytes / 2**30 < floor:
            raise Keep(f"{NOWHERE}: {nbytes / 1e6:.1f} MB to write, {free:.2f} GB free at "
                       f"{folder}, and that would pass the {floor:g} GB floor")


def _fallback(cfg: dict) -> str | None:
    fb = cfg.get("salvage_fallback_dir")
    return os.path.realpath(os.path.expanduser(fb)) if fb else None


def _salvage_target(cfg: dict, wt: str) -> tuple[str | None, str]:
    """The bundle directory, or None and why: salvage_dir when it passes every
    check, else salvage_fallback_dir. The fallback is on the internal disk on purpose: a
    small bundle there frees a tree many times its size (ASK-6433). How much is in it
    already is no reason to refuse; _room() asks the disk."""
    dest, why = _storage_target(cfg, wt)
    fb = _fallback(cfg)
    if dest is not None or fb is None:
        return dest, why
    if _in_protected_archive(fb):
        return None, f"{why}; salvage_fallback_dir is inside the protected archive"
    return fb, ""


def _unlock(wt: str) -> None:
    """Release a stale `git worktree lock` right before the remove. Only reached
    for a lock run() found past lock_stale_days, after the work is saved."""
    r = _git(wt, "rev-parse", "--git-common-dir")
    primary = os.path.dirname(os.path.realpath(os.path.join(wt, r.stdout.strip())))
    _git(primary, "worktree", "unlock", wt)


# ---- The proof: a tree goes only when every byte in it is held elsewhere (ASK-7790) ----
#
# SCAR, 2026-12-22, PR #1505 round 3. The check before a removal was a list of known
# hazards. It asked git one question per hazard (changed files, ignored files, nested
# repos, staged versions) and removed the tree when every answer was empty. An empty
# answer means "nothing I asked about", and one review found sixteen states nobody had
# asked about. So this walks the disk instead. Each file passes only when its bytes are
# in a commit a remote holds, or in the main checkout as another file, or in an archive
# read back by bytes. Anything this cannot prove, or does not recognise, keeps the tree.
#
# The walk, the hashing, the tar and its read-back are disk_janitor.py's. This file adds
# what only a linked tree has: its git folder, its index and its commits.
# RCA: q-system/output/rca/rca-ask7790-reaper-three-rounds-2026-12-22.md
class Keep(Exception):
    """Why this tree stays. The text is the reason in the log."""


_JANITOR = None


def _janitor():
    """disk_janitor.py, which owns the proof. Loaded on first use, because
    disk_janitor.py loads this file the same way to ask where a save goes."""
    global _JANITOR
    if _JANITOR is None:
        spec = importlib.util.spec_from_file_location(
            "disk_janitor_for_reaper", os.path.join(HERE, "disk_janitor.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # Its limit on one save, 50 MB, kept a tree for ever. This copy is the reaper's
        # own, and _room() decides here.
        mod.SAVE_MAX_BYTES = float("inf")
        # It knows secrets by name alone, and pip puts certifi/cacert.pem in every venv.
        mod.secret_name, mod.public = mod.is_secret, set()
        mod.is_secret = lambda path: mod.secret_name(path) and path not in mod.public
        _JANITOR = mod
    return _JANITOR


PUBLIC_PEM = {b"CERTIFICATE", b"TRUSTED CERTIFICATE", b"X509 CRL"}
PEM_MAX_BYTES = 4 * 2**20


def _public_pem(path: str) -> bool:
    """True for a .pem that holds certificates and nothing else. Those are public."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(PEM_MAX_BYTES + 1)
    except OSError:
        return False
    kinds = set(re.findall(rb"-----BEGIN ([^\n-]*)-----", data))
    return (len(data) <= PEM_MAX_BYTES and bool(kinds) and kinds <= PUBLIC_PEM
            and b"PRIVATE KEY" not in data)


def _note_public(top: str, seen: dict) -> None:
    """Tell the janitor's is_secret() which .pem files of this tree are public. Read again
    for each walk and each save, so an answer about one tree is never used for another."""
    dj = _janitor()
    dj.public.clear()
    dj.public.update(rel for rel, st in seen.items() if rel.lower().endswith(".pem")
                     and stat.S_ISREG(st.st_mode) and _public_pem(os.path.join(top, rel)))


def _proof_log(rule: str, path: str, action: str, nbytes: int = 0, reason: str = "",
               tag: str = "") -> None:
    print(f"worktree-reaper: {rule}: {path}: {reason}")


def _ctx(repo: "Repo | None", dest: str | None = None, held_ids: set | None = None):
    """What disk_janitor.py's proof functions read. held_ids is always this file's own
    answer, from GitHub: the janitor's counts a remote on this machine."""
    where = types.SimpleNamespace(_salvage_target=lambda _cfg, _top: (dest, "no save folder"))
    return types.SimpleNamespace(
        home=os.path.expanduser("~"), held_ids=held_ids,
        fleet_repos=[repo.primary] if repo else [], kept_git=[], unsaved=[],
        salvage_store=(where, {}), log=_proof_log)


# Everything git itself leaves in a finished tree's own git folder, counted over 109
# trees on 2026-12-22. Any other name (rebase-merge, sequencer, MERGE_HEAD, modules/,
# index.lock) is an unfinished operation or a submodule's commits, and `git worktree
# remove` deletes it with the tree. An unknown name keeps the tree.
GIT_DIR_KNOWN = {"HEAD", "index", "gitdir", "commondir", "locked", "logs", "refs", "info",
                 "ORIG_HEAD", "FETCH_HEAD", "REBASE_HEAD", "COMMIT_EDITMSG", "MERGE_RR",
                 "AUTO_MERGE", "config.worktree", "runner-exclude", "kipi-salvage.index"}
OBJECT_ID = re.compile(r"\b(?:[0-9a-f]{64}|[0-9a-f]{40})\b")
PRS_MAX = 1000          # what one `gh pr list` returns at most
LOST_TIPS_MAX = 20      # GitHub is asked about at most this many reflog commits per tree


def _git_bytes(cwd: str, *args: str, stdin: bytes | None = None, env: dict | None = None,
               timeout: int = 600) -> bytes:
    """stdout, or Keep. A git call that failed is never an empty answer."""
    try:
        # No optional locks: `git diff` and `git status` write the index back, and then
        # the proof failed on its own write.
        r = subprocess.run(["git", "--no-replace-objects", "--no-optional-locks", "-C", cwd, *args],
                           input=stdin,
                           env=_real_history(env), capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Keep(f"check failed (git {args[0]} timed out after {timeout}s)") from None
    if r.returncode != 0:
        said = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Keep(f"check failed (git {args[0]} exit {r.returncode}: "
                   f"{said[0][:160] if said else 'no output'})")
    return r.stdout


def _names(out: bytes) -> list[str]:
    return [os.fsdecode(p) for p in out.split(b"\0") if p]


def _inner_git(seen: dict) -> None:
    """Any .git below the top is another repo. Its side branches, stashes and edits are
    invisible to this tree's git, and no question put to git found them all.

    Whether a link still works is never asked. disk_janitor.py asked it between two
    removals on 2026-12-23: the first took a repo, so the link to it was dead, and the
    folder that held its worktree went too. A name does not change with the order.
    A bare repo or a separate git dir has no .git name, and its worktree elsewhere breaks
    when this tree goes. HEAD beside objects/ is what git itself looks for."""
    heads, stores = set(), set()
    for rel in seen:
        parts = rel.lower().split(os.sep)
        if ".git" in parts[1:] or (parts[0] == ".git" and len(parts) > 1):
            raise Keep(f"{INNER_REPO}: {rel}")
        if parts[-1] == "head":
            heads.add(tuple(parts[:-1]))
        stores.update(tuple(parts[:i]) for i, part in enumerate(parts) if part == "objects")
    for where in sorted(heads & stores):
        raise Keep(f"{INNER_REPO}: {os.path.join('.', *where)}")


def _leads_in(path: str, here: tuple) -> bool:
    """True when path, or any link it goes through, is in the folder with this identity.
    By identity, because a link may spell the folder in another letter case."""
    for _hop in range(40):
        folder = os.path.realpath(os.path.dirname(path))
        path = os.path.join(folder, os.path.basename(path))
        while folder != os.path.dirname(folder):
            if _folder_id(folder) == here:
                return True
            folder = os.path.dirname(folder)
        if not os.path.islink(path):
            break
        path = os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(path)))
    return _folder_id(path) == here


def _linked_from(wt: str, repo: "Repo") -> None:
    """Keep when a link at the top of the main checkout or of another tree of the repo
    leads in here, or the repo's hooks do. Lanes link node_modules and .venv from a
    finished tree, and the link was dead after the remove; a dead hook is a gate that is
    off with no message. Links deeper down, and scripts, are not looked for."""
    here = _folder_id(wt)
    rows = _names(_git_bytes(repo.primary, "worktree", "list", "--porcelain", "-z"))
    folders = [row[len("worktree "):] for row in rows if row.startswith("worktree ")]
    ways = []
    for folder in [*folders, os.path.join(repo.common_dir, "hooks")]:
        try:
            ways += [e.path for e in os.scandir(folder)
                     if e.is_symlink() and _folder_id(folder) != here]
        except OSError:
            continue                    # a tree whose folder is gone links to nothing
    hooks = _git(repo.primary, "config", "--type=path", "--get", "core.hooksPath").stdout.strip()
    if hooks:
        ways.append(os.path.join(repo.primary, hooks))
    for way in ways:
        if _leads_in(way, here):
            raise Keep(f"{LINKED_FROM}: {way}")


def _wait(gitdir: str | None, seen: dict, cfg: dict, now: float, wait: float) -> None:
    """In front of EVERY removal. A merged tree used to skip it, so a lane that went on
    working after its PR merged could lose its tree in minutes. Any file's write time
    counts, whatever git thinks of the file. ctime too: mv, cp -p, tar and rsync put a
    file here now and keep its old mtime."""
    if gitdir and _just_cut(gitdir, cfg, now):
        raise Keep(JUST_CUT)
    idle = min([_idle_hours(gitdir, now)] if gitdir else [float("inf")])
    if seen:
        # A date in the future is no write; it kept a tree for good.
        idle = min(idle, (now - max(st.st_ctime if st.st_mtime > now else max(st.st_mtime, st.st_ctime)
                                    for st in seen.values())) / 3600)
    if idle < wait:
        raise Keep(f"{TOUCHED}{max(0.0, idle):.1f}h ago, waits {wait}h")


def _tree_commits(gitdir: str) -> set[str]:
    """Every id the tree's own git folder names: its reflogs, its private refs and its
    *_HEAD files. FETCH_HEAD counts in full: a scratch clone it read from can be gone
    (review of 2026-12-22), and GitHub is asked about the rest."""
    ids: set[str] = set()
    files = [os.path.join(gitdir, n) for n in os.listdir(gitdir) if n.endswith("_HEAD")]
    for part in ("logs", "refs"):
        for root, _dirs, names in os.walk(os.path.join(gitdir, part)):
            files += [os.path.join(root, n) for n in names]
    for path in files:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                ids.update(OBJECT_ID.findall(line.split("\t", 1)[0]))
    return {i for i in ids if set(i) != {"0"}}


def _lost_commits(gitdir: str, head: str, repo: "Repo") -> None:
    """Keep when the tree's git folder is the only thing that names some commit: a
    detached commit left behind by a checkout, or the first half of an amend."""
    ids = sorted(_tree_commits(gitdir))
    if not ids:
        return
    kinds = _git_bytes(repo.primary, "cat-file", "--batch-check",
                       stdin="\n".join(ids).encode() + b"\n").decode().splitlines()
    if len(kinds) != len(ids):
        raise Keep("check failed (git did not answer for every commit)")
    loose = [k.split()[0] for k in kinds if k.split()[1] in ("blob", "tree")]
    if loose:       # a private ref can name a file, and no walk of commits finds it
        raise Keep(f"{LOST_COMMIT}: {loose[0][:12]}")
    have = [k.split()[0] for k in kinds if k.split()[1] in ("commit", "tag")]
    if not have:
        return
    # --glob=* and not --all: --all also counts every linked tree's own HEAD, and this
    # tree's goes with the tree. HEAD itself is judged and saved by the caller.
    lost = set(_git_bytes(repo.primary, "rev-list", *have, "--not", head, "--glob=*")
               .decode().split())
    tips = [i for i in have if i in lost]
    if len(tips) > LOST_TIPS_MAX:
        raise Keep(f"{LOST_COMMIT}: {len(tips)} of them")
    for tip in tips:
        if not repo.served(tip):
            raise Keep(f"{LOST_COMMIT}: {tip[:12]}")


def _held_ids(wt: str, repo: "Repo | None", head: str | None, seen: dict) -> tuple[set, dict]:
    """(ids, twins). The blob ids something other than this tree holds: the default branch
    and HEAD when GitHub serves them, and the main checkout's own files. twins is
    {path: id} of the files the main checkout has under the same name."""
    twins: dict = {}
    if repo is None:
        return set(), twins
    dj = _janitor()
    held = set(repo.held())
    if head and head in repo.elsewhere(head):
        held.update(bytes.fromhex(i) for i in _git_bytes(
            wt, "rev-list", "--objects", "--no-object-names", head, "--not", *repo.elsewhere())
            .decode().split())
    # The main checkout holds a file only as ANOTHER file. A folder there that links
    # into this tree showed the tree its own bytes.
    mine = {(st.st_dev, st.st_ino) for st in seen.values()}
    for rel, st in seen.items():
        twin = os.path.join(repo.primary, rel)
        try:
            ts = os.lstat(twin)
            if (stat.S_ISREG(ts.st_mode) and ts.st_size == st.st_size
                    and (ts.st_dev, ts.st_ino) not in mine):
                twins[rel] = dj.content_id(twin, ts)
        except (OSError, dj.Kept):
            continue
    held.update(twins.values())
    return held, twins


def _walk(wt: str, repo: "Repo | None", own_tree: bool) -> dict:
    """Every file in the tree, or Keep: unreadable, locked, on another volume, or with
    another repo or linked tree inside."""
    dj = _janitor()
    try:
        seen = dj.entries(wt, _ctx(repo), own_tree=own_tree)
    except dj.Kept as exc:
        if exc.tag != "skip-worktree":
            raise Keep(exc.reason) from exc
        # A submodule's .git is a file too, and no inner tree will ever go first there.
        at = os.path.join(wt, exc.reason.rpartition(" at ")[2])
        try:
            with open(at, encoding="utf-8", errors="replace") as fh:
                module = "/modules/" in fh.readline()
        except OSError:
            module = False
        raise Keep(f"{INNER_REPO if module else INNER_TREE}: {exc.reason}") from exc
    _inner_git(seen)
    _note_public(wt, seen)
    return seen


def _unheld(wt: str, repo: "Repo | None", held: set, twins: dict,
            own_tree: bool) -> tuple[dict, dict]:
    """(seen, save): every file in the tree, and the ones to save: what nothing else holds,
    and what git does not track here. An old commit can hold the bytes of an ignored file
    under another name, and then nothing said which file it was."""
    dj = _janitor()
    try:
        seen, save, names = dj.prove_named(_ctx(repo, held_ids=held), wt, own_tree=own_tree)
        for rel, cid in save.items():
            if cid is None:     # over 100 MB, so not hashed; the read-back needs the id
                save[rel] = dj.content_id(os.path.join(wt, rel), seen[rel])
        if own_tree:
            # Not a file git was told to look away from (assume-unchanged, skip-worktree).
            tracked = {row[2:] for row in _names(_git_bytes(wt, "ls-files", "-v", "-z"))
                       if row[0] == "H"}
            for rel, said in names.items():
                if (OBJECT_ID.fullmatch(said) and rel not in tracked and not dj.is_secret(rel)
                        and twins.get(rel) != bytes.fromhex(said)):
                    save[rel] = bytes.fromhex(said)
    except dj.Kept as exc:
        raise Keep(exc.reason) from exc
    _inner_git(seen)
    if own_tree:
        save.pop(".git", None)     # git's own pointer to the git folder; it writes it again
    return seen, save


def _status(wt: str) -> list[tuple[str, str]]:
    """(two-letter state, path) of each file that is not as HEAD has it, submodules left out.
    `git status`, because `git diff` writes the index back even when told to take no lock."""
    return [(row[:2], row[3:]) for row in _names(_git_bytes(
        wt, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all",
        "--ignore-submodules=all"))]


def _deleted(wt: str, seen: dict) -> list[str]:
    """Files HEAD has and the tree does not. `ls-files --deleted` missed every `git rm`
    and `git mv`, so a restore brought those files back (review of 2026-12-22)."""
    # "h" is assume-unchanged: git status says nothing about such a file.
    hidden = [row[2:] for row in _names(_git_bytes(wt, "ls-files", "-v", "-z")) if row[0] == "h"]
    gone = [p for state, p in _status(wt) if "D" in state and state[0] != "A"]
    return [p for p in hidden + gone if p not in seen]


def _staged(wt: str) -> bool:
    """True when the index is not HEAD. It used to look for a staged version that nothing
    else held, so a submodule's new commit and a mode change went with no record (review
    of 2026-12-23). An index in conflict (a stash pop leaves no MERGE_HEAD) is unfinished
    work, and it keeps the tree."""
    torn = _git_bytes(wt, "ls-files", "-u", "-z")
    if torn:
        raise Keep(f"{UNFINISHED}: {os.fsdecode(torn.split(bytes(1))[0].partition(bytes([9]))[2])}"
                   f" is in conflict")
    return bool(_git_bytes(wt, "diff", "--cached", "--name-only", "-z", "--no-renames",
                           "--ignore-submodules=none", "HEAD"))


class Proof:
    """What was proven about one tree, to compare with it again just before it goes."""

    def __init__(self, wt: str, repo: "Repo", cfg: dict, now: float, wait: float):
        out = _git_bytes(wt, "rev-parse", "--absolute-git-dir", "HEAD").decode().splitlines()
        self.gitdir, self.head = out[:2]
        self.stamps = _git_stamps(self.gitdir)
        seen = _walk(wt, repo, own_tree=True)
        _wait(self.gitdir, seen, cfg, now, wait)
        odd = sorted(n for n in os.listdir(self.gitdir)
                     if n not in GIT_DIR_KNOWN and not n.startswith("sharedindex."))
        if odd:
            raise Keep(f"{UNFINISHED}: {odd[0]}")
        _lost_commits(self.gitdir, self.head, repo)
        _linked_from(wt, repo)
        self.seen, self.save = _unheld(wt, repo, *_held_ids(wt, repo, self.head, seen), own_tree=True)
        self.staged = _staged(wt)
        self.dirty = bool(_git_bytes(wt, "status", "--porcelain", "--untracked-files=normal",
                                     "--ignore-submodules=none").strip())
        self.deleted: list[str] = []
        self._changed(wt)

    def _changed(self, wt: str) -> None:
        """Save each changed file even when some remote has the same bytes, so a restore
        puts it back where it was. This only ever adds to what the walk found."""
        dj = _janitor()
        for _state, rel in _status(wt):
            st = self.seen.get(rel)
            if st is not None and rel not in self.save and not dj.is_secret(rel):
                try:
                    self.save[rel] = dj.content_id(os.path.join(wt, rel), st)
                except dj.Kept as exc:
                    raise Keep(exc.reason) from exc
        self.deleted = _deleted(wt, self.seen)

    @property
    def nbytes(self) -> int:
        return sum(self.seen[rel].st_size for rel in self.save)

    def still_true(self, wt: str) -> bool:
        dj = _janitor()
        try:
            dj.check_unchanged(_ctx(None), wt, self.seen, own_tree=True)
        except dj.Kept:
            return False
        return _git_stamps(self.gitdir) == self.stamps


def _git_stamps(gitdir: str) -> list:
    out = []
    for name in ("HEAD", "index", os.path.join("logs", "HEAD")):
        try:
            st = os.lstat(os.path.join(gitdir, name))
            out.append((name, st.st_ino, st.st_size, st.st_mtime_ns))
        except OSError:
            out.append((name, None))
    return out


def _place(wt: str, cfg: dict, nbytes: float) -> str:
    """The folder a save of nbytes goes to, or Keep."""
    if not cfg.get("salvage_dir"):
        raise Keep(f"{NOWHERE}: no salvage_dir")
    dest, why = _salvage_target(cfg, wt)
    if dest is None:
        raise Keep(f"{NOWHERE}: {why}")
    _room(cfg, {dest: nbytes})
    return dest


def _open_place(wt: str, cfg: dict, nbytes: float) -> str:
    dest = _place(wt, cfg, nbytes)
    if dest == _fallback(cfg):       # never mkdir under /Volumes (unmount)
        try:
            os.makedirs(dest, exist_ok=True)
        except OSError as exc:
            raise Keep(f"{NOWHERE}: {dest}: {exc}") from exc
        if not os.access(dest, os.W_OK | os.X_OK):
            raise Keep(f"{NOWHERE}: {dest} cannot be written")
    return dest


def _save_files(wt: str, cfg: dict, seen: dict, save: dict, prefix: str) -> str | None:
    """The archive that holds `save`, read back by bytes, or None when there is nothing
    to save. Its name comes from its content, so a run that repeats finds it there."""
    if not save:
        return None
    dj = _janitor()
    dest = _open_place(wt, cfg, sum(seen[rel].st_size for rel in save))
    _note_public(wt, seen)
    try:
        return dj.save_proven(_ctx(None, dest), wt, seen, save, prefix=prefix)
    except dj.Kept as exc:
        raise Keep(exc.reason) from exc


def _index_commit(wt: str, gitdir: str, head: str) -> str:
    """HEAD, or a commit of the index when it differs from HEAD. write-tree runs on a
    copy, and refuses an index in conflict, which keeps the tree."""
    idx = os.path.join(gitdir, "kipi-salvage.index")
    try:
        shutil.copyfile(os.path.join(gitdir, "index"), idx)
        tree = _git_bytes(wt, "write-tree", env=dict(os.environ, GIT_INDEX_FILE=idx)).decode().strip()
    finally:
        _unlink(idx)
    if tree == _git_bytes(wt, "rev-parse", head + "^{tree}").decode().strip():
        return head
    # Fixed dates and name: the same index gives the same commit, so a run that repeats
    # finds its own bundle and writes no second one.
    fixed = {f"GIT_{who}_{what}": val for who in ("AUTHOR", "COMMITTER")
             for what, val in (("NAME", "kipi-salvage"), ("EMAIL", "kipi-salvage@localhost"),
                               ("DATE", "2026-12-22T00:00:00Z"))}
    return _git_bytes(wt, "commit-tree", tree, "-p", head, "-m",
                      f"kipi-salvage: what was staged in {wt}",
                      env=dict(os.environ, **fixed)).decode().strip()


def _save_commits(wt: str, repo: "Repo", cfg: dict, commit: str, head: str) -> tuple[str, str | None]:
    """(ref, verified bundle). No bundle when GitHub serves every commit already.

    The bundle leaves out only what the DEFAULT branch has. It used to leave out every
    remote branch, so a bundle cut from a feature branch did not restore once that
    branch was deleted (PR #1505 round 3)."""
    tag = hashlib.sha1(wt.encode()).hexdigest()[:8]
    # git refuses a ref name with a space, a "~" or a leading dot. The tag keeps it unique.
    base_name = re.sub(r"[^A-Za-z0-9_-]+", "_", os.path.basename(wt))
    name = f"{base_name}-{tag}-{commit[:12]}"
    away = repo.elsewhere(head)
    _no_secret(wt, away, commit)
    ref = SALVAGE_REF + name
    there = _git(wt, "rev-parse", "--verify", "-q", ref).stdout.strip()
    if there and there != commit:
        raise Keep(f"{ref} exists already and names another commit")
    fresh = not there
    _git_bytes(wt, "update-ref", ref, commit)
    if not _git_bytes(wt, "rev-list", "-n", "1", commit, "--not", *away).strip():
        return ref, None
    base = repo.default_ref()
    skip = ["--not", base] if base else []
    part = None
    try:
        if not base and os.path.lexists(os.path.join(repo.common_dir, "shallow")):
            raise Keep("a shallow repo GitHub does not have; its bundle would not restore alone")
        dest = _open_place(wt, cfg, 0)
        bundle = os.path.join(dest, f"{os.path.basename(repo.primary)}__{name}.bundle")
        if os.path.exists(bundle):
            _check_bundle(wt, bundle, commit, skip)
            return ref, bundle
        # Asked before a byte is written. The read-back unpacks a second copy in the temp
        # folder. git's estimate counts loose objects, up to 11 times a packed bundle
        # (PR #992), so near the floor it can keep a tree one run longer.
        size = int(_git_bytes(wt, "rev-list", "--objects", "--disk-usage", commit, *skip))
        _room(cfg, {dest: size, tempfile.gettempdir(): size})
        part = f"{bundle}.{os.getpid()}.part"
        _git_bytes(wt, "bundle", "create", part, ref, *skip)
        with open(part, "rb") as fh:
            os.fsync(fh.fileno())
        _check_bundle(wt, part, commit, skip)
        os.rename(part, bundle)
        return ref, bundle
    except (Keep, OSError, subprocess.TimeoutExpired) as exc:
        # Only this run's own half-made copy. The work is still in the tree.
        _unlink(part)
        if fresh:
            _git(wt, "update-ref", "-d", ref, commit)
        if isinstance(exc, Keep):
            raise
        raise Keep(f"bundle not written ({type(exc).__name__})") from exc


def _no_secret(wt: str, away: list[str], commit: str) -> None:
    """Keep when a commit that would go to the bundle holds a secret file, even one that a
    later commit removes."""
    dj = _janitor()
    out = _git_bytes(wt, "rev-list", "--objects", commit, "--not", *away)
    for row in out.split(b"\n"):
        name = os.fsdecode(row.partition(b" ")[2])
        if name and dj.secret_name(name):   # by name: the file on disk is another version
            raise Keep(f"{name} is a secret file in a commit no remote holds; it is never archived")


def _check_bundle(wt: str, bundle: str, commit: str, skip: list[str]) -> None:
    """Unpack the bundle into an empty object store and find every object there. `git
    bundle verify` reads only the header: it passed a bundle cut to 2,000 bytes."""
    _git_bytes(wt, "bundle", "verify", "-q", bundle)
    if commit not in _git_bytes(wt, "bundle", "list-heads", bundle).decode().split():
        raise Keep(f"bundle not verified: {bundle} does not hold {commit[:12]}")
    store = os.path.join(_common_dir(wt), "objects")
    with tempfile.TemporaryDirectory(prefix="kipi-reaper-bundle-") as tmp:
        os.makedirs(os.path.join(tmp, "pack"))
        alone = dict(os.environ, GIT_OBJECT_DIRECTORY=tmp)
        alone.pop("GIT_ALTERNATE_OBJECT_DIRECTORIES", None)
        _git_bytes(wt, "bundle", "unbundle", bundle,
                   env=dict(alone, GIT_ALTERNATE_OBJECT_DIRECTORIES=store))
        want = _git_bytes(wt, "rev-list", "--objects", "--no-object-names", commit, *skip)
        got = _git_bytes(wt, "cat-file", "--batch-check", stdin=want, env=alone)
        if b" missing" in got or got.count(b"\n") != want.count(b"\n"):
            raise Keep(f"bundle not verified: {bundle} lacks objects of {commit[:12]}")


def _record(wt: str, repo: "Repo", cfg: dict, head: str, stamp: str) -> dict:
    dest = _salvage_target(cfg, wt)[0] if cfg.get("salvage_dir") else None
    b = _git(wt, "symbolic-ref", "--short", "-q", "HEAD")
    return {"tree": wt, "branch": b.stdout.strip() or "HEAD", "head": head, "commit": head,
            "ref": None, "bundle": None, "files_tar": None, "deleted": [], "ts": stamp,
            "dir": dest, "target": "fallback" if dest and dest == _fallback(cfg) else "storage"}


def _sole(folder: str) -> int:
    """An flock on the folder itself, so two reapers (launchd and kipi-dispatch.sh) never
    write one tree's archive at once. It leaves no file behind. Close the fd to end it."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise Keep(OTHER_RUN) from None
    return fd


def save_and_remove(wt: str, repo: "Repo", cfg: dict, proof: Proof, commits: bool,
                    unlock: bool = False) -> tuple[str, str]:
    """The ONE way a tree goes: save, record, prove it unchanged, remove.

    ("removed" | "kept" | "failed", reason). `commits` is True when HEAD may be on no
    remote. Nothing here deletes a save. git deletes file by file and reports a failure
    at the end, so after a failed remove the save can be the only copy left."""
    rec = _record(wt, repo, cfg, proof.head, time.strftime("%Y%m%dT%H%M%S"))
    fd = None
    try:
        fd = _sole(proof.gitdir)
        if proof.save:
            _open_place(wt, cfg, proof.nbytes)      # room for the files, before a ref is written
        if proof.staged:
            rec["commit"] = _index_commit(wt, proof.gitdir, proof.head)
        if commits or rec["commit"] != proof.head:
            rec["ref"], rec["bundle"] = _save_commits(wt, repo, cfg, rec["commit"], rec["head"])
        rec["files_tar"] = _save_files(wt, cfg, proof.seen, proof.save, "tree")
        rec["deleted"] = proof.deleted
        saved = rec["ref"] or rec["files_tar"] or rec["deleted"]
        rec["removed"] = False
        if saved:
            # Before the remove: a crash inside it still leaves a record.
            if not _log_salvage(rec):
                raise Keep(f"{NOWHERE}: {SALVAGE_LOG} could not be written")
        # Last of all, so nothing slow stands between these and the remove: a walk, the 0.3s
        # census, which sees a process that arrived during that walk, and the walk again,
        # for a write during the census by a process that has ended (review of 2026-12-23).
        if not proof.still_true(wt):
            raise Keep("the tree changed during salvage")
        live = held_dirs()
        if live is None:
            raise Keep("process census failed")
        if _in_use(wt, live):
            raise Keep("a process is working in it")
        if not proof.still_true(wt):
            raise Keep("the tree changed during salvage")
        if unlock:
            _unlock(wt)
        done, err = remove(wt, force=proof.dirty)
        if done and saved:
            _log_salvage({**rec, "removed": True})
    except Keep as exc:
        return "kept", str(exc)
    finally:
        if fd is not None:
            os.close(fd)
    notes = []
    if rec["ref"]:
        notes.append(f"salvaged to {rec['ref']}, {rec['bundle'] or 'already on a remote'}")
    if rec["files_tar"]:
        notes.append(f"{len(proof.save)} files saved to {rec['files_tar']}")
    return ("removed", "; ".join(notes)) if done else ("failed", "; ".join([err, *notes]))


def _unlink(path: str | None) -> None:
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


def _log_salvage(rec: dict) -> bool:
    """One row in the folder the save went to (probed, or the fallback). Opening
    salvage_dir blindly had no timeout under launchd (ASK-6433)."""
    try:
        if rec["target"] == "fallback":   # never mkdir under /Volumes (unmount)
            os.makedirs(rec["dir"], exist_ok=True)
        with open(os.path.join(rec["dir"], SALVAGE_LOG), "a") as fh:
            fh.write(json.dumps(rec) + "\n")
        return True
    except (OSError, TypeError) as exc:
        print(f"worktree-reaper: salvage log not written ({exc})", file=sys.stderr)
        return False


# ---- Orphans: a tree whose git dir is gone (ASK-7790) ----
#
# Measured 2026-12-21: 7 trees read "git cannot read it". Each `.git` file named
# a git dir under ~/projects/chief/.git/worktrees that no longer existed, so git
# no longer knows the tree and `git worktree remove` cannot reach it. Those were
# the last keeps with no exit. This job never deletes a folder itself: it writes
# a tar, lists it back to prove it holds the tree, records it in orphan_manifest,
# and disk_janitor.py's rule reaper-orphans (allowlist, live gate, symlink
# refusal, log) deletes the folder once its archive is on record.
def tree_fingerprint(path):
    """sha256 over every entry's relative path, type, size, mode, mtime_ns and
    content (a symlink's target), symlinks not followed. ASK-7790 review #1354: a manifest row named only a
    path, so work written after the archive, or a new tree at the same path,
    would have been deleted unarchived. The janitor deletes only when this
    matches the value recorded at archive time. The same function is in
    worktree-reaper.py and disk_janitor.py; a test pins that they agree."""
    import hashlib as _h, stat as _s
    h = _h.sha256()
    for root, dirs, files in os.walk(path, followlinks=False):
        dirs.sort()
        for name in sorted(dirs + files):
            p = os.path.join(root, name)
            try:
                st = os.lstat(p)
            except OSError:
                h.update(b"?" + p.encode("utf-8", "surrogateescape"))
                continue
            kind = "d" if _s.S_ISDIR(st.st_mode) else "l" if _s.S_ISLNK(st.st_mode) else "f"
            rel = os.path.relpath(p, path)
            h.update(("%s\0%s\0%d\0%o\0%d\n" % (rel, kind, st.st_size, st.st_mode, st.st_mtime_ns))
                     .encode("utf-8", "surrogateescape"))
            # The bytes too (review #1354 round 2): a same-size rewrite with its
            # mtime put back must not match. Orphans are capped at salvage_max_mb.
            try:
                if kind == "l":
                    h.update(os.readlink(p).encode("utf-8", "surrogateescape"))
                elif _s.S_ISREG(st.st_mode):
                    with open(p, "rb") as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b""):
                            h.update(chunk)
            except OSError:
                h.update(b"?unreadable")
    return h.hexdigest()


def archive_orphan(wt: str, why: str, cfg: dict, held: frozenset, now: float) -> str:
    """Archive a lost tree whole, then hand it to the janitor. The proof comes first,
    even when a row names it already: a row says a tar exists, and nothing about a live
    tree or a secret put in the folder since (PR #1505 round 3)."""
    manifest = os.path.expanduser(cfg.get("orphan_manifest") or "")
    if not manifest or not cfg.get("salvage_dir"):
        return why
    dj = _janitor()
    real = os.path.realpath(wt)
    home = _lost_repo(real, cfg)
    repo = Repo(os.path.join(home, ".git")) if home else None
    fd = None
    try:
        if _in_use(real, held):
            raise Keep("a process is working in it")
        fd = _sole(real)
        fp = tree_fingerprint(real)
        seen = _walk(real, repo, own_tree=False)
        _wait(None, seen, cfg, now, cfg.get("salvage_idle_hours", 72))
        seen, unheld = _unheld(real, repo, *_held_ids(real, repo, None, seen), own_tree=False)
        found = _recorded(manifest, real, fp)
        if found == real:
            return f"{why}; archived; {JANITOR_EXIT}"
        if found:
            # The janitor deletes only a folder the record names, so a copy gets its own
            # row and shares the tar. Without it the log promised a delete that never came.
            return _record_orphan(manifest, real, found, fp, why)
        # The whole tree, not only what no remote has: its git folder is gone, so nothing
        # else says which commit it stood on. Secrets stay in the list, and save_proven
        # refuses them: the janitor deletes by the row, later, when the main checkout may
        # no longer have the same secret. So a lost tree with a secret gets no row.
        save = {rel: unheld[rel] if rel in unheld else dj.content_id(os.path.join(real, rel), st)
                for rel, st in seen.items() if not stat.S_ISSOCK(st.st_mode)}
        tar = _save_files(real, cfg, seen, save, "orphan")
        if tree_fingerprint(real) != fp:
            raise Keep("the tree changed during salvage")
        return _record_orphan(manifest, real, tar, fp, why)
    except (Keep, dj.Kept) as exc:
        return f"{why}; not archived: {exc.reason if isinstance(exc, dj.Kept) else exc}"
    finally:
        if fd is not None:
            os.close(fd)


def _recorded(manifest: str, real: str, fp: str) -> str | None:
    """real when a row already names this folder as it is now, else the tar of an equal
    copy under the same folder name, else None."""
    copy_of = None
    try:
        with open(manifest, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if (not rec.get("verified") or rec.get("fingerprint") != fp
                        or not os.path.isfile(rec.get("tar", ""))):
                    continue
                if rec.get("tree") == real:
                    return real
                if os.path.basename(rec.get("tree") or "") == os.path.basename(real):
                    copy_of = rec["tar"]
    except OSError:
        pass
    return copy_of


def _record_orphan(manifest: str, real: str, tar: str, fp: str, why: str) -> str:
    """Append the row disk_janitor.py deletes by, and say what happens next."""
    try:
        os.makedirs(os.path.dirname(manifest), exist_ok=True)
        with open(manifest, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"tree": real, "tar": tar, "verified": True, "fingerprint": fp,
                                 "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
    except OSError as exc:
        return f"{why}; archived to {tar} but not recorded ({exc})"
    return f"{why}; archived to {tar}; {JANITOR_EXIT}"


KEPT_INLINE = 10            # trees named in the alarm text; the rest are in the file
KEPT_DU_TIMEOUT_S = 180     # one du over 111 trees measured 9.3 s on 2026-12-21


def kept_by_size(kept: list) -> list:
    """[(kb, path, reason)] for the kept trees, largest first.

    ASK-7790: the alarm said only "see the log", and the log listed 125 trees in
    walk order with no sizes, so its ticket named nothing to free. One du call
    for all trees, bounded: a hung du must not hold the alarm, so on a timeout
    every tree is listed with size -1 and the reason still shows."""
    paths = [wt for wt, _ in kept if os.path.isdir(wt)]
    sizes: dict = {}
    if paths:
        try:
            r = subprocess.run(["du", "-sk", *paths], capture_output=True, text=True,
                               timeout=KEPT_DU_TIMEOUT_S)
            for line in r.stdout.splitlines():
                kb, _, p = line.partition("\t")
                if kb.isdigit():
                    sizes[p] = int(kb)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"worktree-reaper: kept sizes not measured ({exc})", file=sys.stderr)
    now = time.time()
    rows = [(sizes.get(wt, -1), wt, why, _age_h(wt, now)) for wt, why in kept if wt in paths]
    return sorted(rows, key=lambda r: r[0], reverse=True)


def _age_h(wt: str, now: float) -> float:
    """Hours since git touched the tree, or since the folder changed when git
    cannot read it (ASK-7790: a keep with no exit is reported with its age)."""
    r = _git(wt, "rev-parse", "--absolute-git-dir")
    if r.returncode == 0 and r.stdout.strip():
        h = _idle_hours(r.stdout.strip(), now)
        if h != float("inf"):
            return h
    try:
        return (now - os.path.getmtime(wt)) / 3600
    except OSError:
        return -1.0


def _age(h: float) -> str:
    return "idle unknown" if h < 0 else f"idle {h / 24:.1f}d" if h >= 24 else f"idle {h:.0f}h"


def _row_tail(why: str, h: float) -> str:
    ends = keep_exit(why)
    return f"{_age(h)}, {NO_EXIT}" if ends is None else _age(h)


def _size(kb: int) -> str:
    return "size unknown" if kb < 0 else f"{kb / 2**20:.1f} GB" if kb >= 2**20 else f"{kb // 1024} MB"


def _short(wt: str) -> str:
    return os.path.join(*wt.rstrip("/").split("/")[-2:])


def kept_text(rows: list, report: str | None) -> str:
    """The alarm's tail: what the reaper kept, largest first, and why."""
    if not rows:
        return ""
    known = sum(r[0] for r in rows if r[0] > 0)
    head = "; ".join(f"{_size(kb)} {_short(wt)} ({why}) {_row_tail(why, h)}"
                     for kb, wt, why, h in rows[:KEPT_INLINE])
    more = len(rows) - KEPT_INLINE
    tail = f"; {more} more" if more > 0 else ""
    where = f" Full list: {report}" if report else ""
    return (f" Kept {len(rows)} worktrees, {_size(known)} in all. Largest first: "
            f"{head}{tail}.{where}")


def write_kept_report(rows: list, report: str) -> bool:
    """Every kept tree, one per line, for the ticket to point at. Written with
    a temp file and rename so a reader never sees half a list."""
    try:
        os.makedirs(os.path.dirname(report), exist_ok=True)
        tmp = f"{report}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(f"# worktree-reaper kept trees, largest first, {time.strftime('%Y-%m-%dT%H:%M:%S')}; "
                     f"columns: size, path, reason, idle, what ends the keep\n")
            for kb, wt, why, h in rows:
                fh.write(f"{_size(kb)}\t{wt}\t{why}\t{_age(h)}\t{keep_exit(why) or NO_EXIT}\n")
        os.replace(tmp, report)
        return True
    except OSError as exc:
        print(f"worktree-reaper: kept list not written ({exc})", file=sys.stderr)
        return False


def _memory_cause() -> str:
    """memory_cause.py's one line (ASK-7790): on 2026-12-21 the low disk was
    swap. A helper that cannot load says so and never stops the alarm."""
    try:
        spec = importlib.util.spec_from_file_location(
            "memory_cause", os.path.join(HERE, "memory_cause.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.cause_line()
    except Exception:
        return "swap: could not read"


def alarm(cfg: dict, free: float, kept: list | None = None, rows: list | None = None) -> int:
    # LOG ONLY, NO TICKET (founder ruling 2026-12-21, ASK-7790: "Never open a
    # ticket on that stop"). This used to file through alert-to-linear.py; its
    # ticket (ASK-7803) asked Sana to free disk that was macOS swap, which no
    # ticket builder can change. The ALARM line and the kept list below go to
    # ~/.config/kipi/worktree-reaper.out, the same file the ticket pointed at.
    if rows is None:
        rows = kept_by_size(kept or [])
        report = os.path.expanduser(cfg["kept_report"]) if cfg.get("kept_report") else None
        if report and not (rows and write_kept_report(rows, report)):
            report = None
    else:
        report = os.path.expanduser(cfg["kept_report"]) if rows else None
    print(f"worktree-reaper: ALARM free={free:.1f}GB floor={cfg['alarm_below_gb']}GB; {_memory_cause()}")
    tail = kept_text(rows, report).strip()
    if tail:
        print(f"worktree-reaper: {tail}")
    return 0


def run(cfg: dict, apply: bool, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    cfg.pop("_probe", None)   # each run probes salvage_dir again (ASK-6433)
    held = held_dirs()
    if held is None:
        print("worktree-reaper: could not list open working directories; removing nothing")
    repos: dict = {}
    removed, kept, failed, gone = [], [], [], []
    pinned = []
    unread = []
    planned = 0
    listed: set = set()
    trees = candidates(cfg, unread, listed)
    plists, bad_plists = read_plists(cfg)
    for path in bad_plists:
        print(f"worktree-reaper: plist not read, so nothing is removed: {path}")
    if not bad_plists:
        rest = []
        named = _plist_folders(plists)
        for wt in trees:
            why = pinned_why(wt, cfg, plists, named)
            if why:
                pinned.append((wt, why))
            else:
                rest.append(wt)
        trees = rest
    else:
        # Fail closed: a plist we could not read may name a live checkout.
        # Pattern pins are still known; nothing else is judged or removed.
        for wt in trees:
            why = _pattern_pin(wt, cfg)
            if why:
                pinned.append((wt, why))
            else:
                kept.append((wt, PLISTS_UNREAD))
        trees = []
    closed = closed_tickets(cfg, trees) if held is not None else {}
    for wt in trees:
        proof = repo = None
        if held is None:
            kept.append((wt, "process census failed"))
            continue
        try:
            ok, why = verdict(wt, repos, held, cfg, now)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            ok, why = False, f"check failed ({exc})"
        if why == GONE:
            gone.append(wt)
            continue
        salvaging = False
        if not ok:
            try:
                ok, why = salvage_verdict(wt, why, repos, held, cfg, now)
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                ok, why = False, f"{why}; salvage check failed ({exc})"
            salvaging = ok
        if ok:
            # THE chokepoint: nothing below runs without a Proof, and a dry run makes
            # the same one, so it names the same trees --apply would remove.
            if closed.get(wt):
                why += f"; ticket {closed[wt]} is closed"
            # The shorter clock, for a merged tree too: held 6h each, merged trees stopped
            # dispatch at its disk floor (2026-12-21). The proof guards the files; this
            # wait is only for an agent that is still working in the tree.
            wait = cfg.get("salvage_idle_hours", cfg["min_idle_hours"])
            if not salvaging or closed.get(wt):
                wait = min(wait, cfg["min_idle_hours"])
            try:
                common = _common_dir(wt)
                repo = repos.setdefault(common, Repo(common))
                proof = Proof(wt, repo, cfg, now, wait)
                if proof.save:
                    _place(wt, cfg, proof.nbytes)
            except Keep as exc:
                ok, why = False, f"{why}; {exc}"
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                ok, why = False, f"{why}; check failed ({type(exc).__name__}: {exc})"
        if not ok and why.startswith(ORPHAN) and wt in listed:
            # Its commit and index are safe in the repo that moved. An archive of the files
            # alone let the janitor delete the only name they had.
            why = f"{MOVED} ({why})"
        if not ok and why.startswith(ORPHAN) and apply:
            try:
                why = archive_orphan(wt, why, cfg, held, now)
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                why = f"{why}; not archived: check failed ({type(exc).__name__}: {exc})"
        stale = False
        if ok:
            days = _stale_lock_days(proof.gitdir, cfg, now)
            if days is not None:
                stale = True
                why += f"; its git worktree lock is {days:.0f}d old, past lock_stale_days"
        if not ok:
            kept.append((wt, why))
        elif not apply:
            note = f"; {len(proof.save)} files saved first" if proof.save else ""
            removed.append((wt, why + note + ", dry run"))
        else:
            planned += 1
            # save_and_remove takes the open-file census again, right before the
            # remove (PR #556 review): the one from the start of the pass cannot see
            # an agent that resumed a dormant tree while earlier ones were checked.
            # A review tree is CLAIMED first and held through the remove, so a
            # review that claimed since the verdict keeps it, and one that comes
            # after is turned away (PR #731 round 1, finding 1).
            claim = None
            if _is_review_tree(wt):
                claim, busy = _claim_review_tree(wt)
                if claim is None:
                    kept.append((wt, busy))
                    continue
            try:
                try:
                    status, msg = save_and_remove(wt, repo, cfg, proof, commits=salvaging,
                                                  unlock=stale)
                except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    status, msg = "failed", f"remove raised {type(exc).__name__}: {exc}"
                if status != "failed":
                    msg = why + (f"; {msg}" if msg else "")
                {"removed": removed, "kept": kept, "failed": failed}[status].append((wt, msg))
            finally:
                _release_review_claim(claim)
    for label, rows in (("removed", removed), ("kept", kept), ("FAILED", failed)):
        for wt, why in rows:
            print(f"{label}: {wt} ({why})")
    for wt in gone:
        print(f"gone: {wt} ({GONE})")
    for wt, why in pinned:
        print(f"pinned: {wt} ({why})")
    unread = sorted(set(unread))
    free = free_gb()
    lookup_failed = sum(1 for _, why in kept if why == LOOKUP_FAILED)
    # Two ways to do nothing that used to exit 0: GitHub answered for no repo at all,
    # and a tree was ready to go with nowhere to put its save.
    asked = [r for r in repos.values() if r._looked_up and r.slug()]
    no_answers = bool(asked) and all(r._prs is None for r in asked)
    told = [a for r in repos.values() for a in r._on_github.values()]
    no_answers = no_answers or bool(told) and all(a is None for a in told)
    nowhere = [wt for wt, why in kept if NOWHERE in why]
    if no_answers:
        print("worktree-reaper: GitHub answered no lookup, so this run exits 1")
    if nowhere:
        print(f"worktree-reaper: {len(nowhere)} trees had {NOWHERE}, so this run exits 1")
    # A tree the reaper tried and failed to remove still holds its disk, so
    # it belongs on the list (PR #1329 review, round 1, major).
    held_disk = kept + [(wt, f"remove failed: {why}") for wt, why in failed]
    no_exit = [wt for wt, why in held_disk if keep_exit(why) is None]
    print(f"worktree-reaper: removed={len(removed)} kept={len(kept)} failed={len(failed)} "
          f"pr_lookup_failed={lookup_failed} no_exit={len(no_exit)} "
          f"ticket_closed={len(closed)} pinned={len(pinned)} "
          f"unread_repos={len(unread)} unread_plists={len(bad_plists)} free={free:.1f}GB apply={apply}")
    for wt in no_exit:
        print(f"worktree-reaper: {NO_EXIT}: {wt} ({dict(held_disk)[wt]})")
    if apply:
        print(f"worktree-reaper: planned={planned} done={len(removed)}")
    alarmed = apply and free < cfg["alarm_below_gb"]
    rows = None
    if apply and cfg.get("kept_report"):
        # Written on EVERY apply run (ASK-7790). It used to be written only under
        # the disk floor, so a tree no rule would ever end sat unreported while
        # the disk had room: the ruling says no tree is kept silently forever.
        rows = kept_by_size(held_disk)
        if not write_kept_report(rows, os.path.expanduser(cfg["kept_report"])):
            rows = None   # alarm() then retries the write and names no file it lacks
            # (PR #1348 round 1, minor)
    if alarmed:
        alarm(cfg, free, held_disk, rows)
    return {"removed": [w for w, _ in removed], "kept": dict(kept),
            "failed": [w for w, _ in failed], "free_gb": free, "alarmed": alarmed,
            "pr_lookup_failed": lookup_failed, "planned": planned, "gone": gone,
            "pinned": [w for w, _ in pinned], "unread": unread,
            "blind": held is None or bool(bad_plists) or no_answers or bool(nowhere)}


# ASK-5858 SCAR, 2026-11-27/28: an agent's capability-gate load test left 9
# busy loops (see HOG_LOOP) running 18h27m with ppid 1 (load 280 on 10 cores,
# a 120s test took 343s). They ignored TERM. This job already runs daily, so the
# hog sweep lives here and builds no new job. A load test must end with
# `trap 'kill $HOGS' EXIT`; this sweep is the backstop when it does not.
HOG_LOOP = "while :; do :; done"
SNAPSHOT_DIR = "/shell-snapshots/"
SNAPSHOT_MIN_AGE_S = 2 * 3600
SNAPSHOT_MIN_CPU = 30.0
# Never killed, whatever else matches: the fleet's own long jobs. First word only
# for claude/codex, because ~/.claude/shell-snapshots holds ".claude" in the very
# path the snapshot rule targets.
PROTECTED_EXE = {"claude", "codex"}
PROTECTED_ANY = re.compile(r"kipi-dispatch|linear-worker")


def _etime_s(txt: str) -> int:
    """ps etime [[dd-]hh:]mm:ss -> seconds."""
    days, _, rest = txt.rpartition("-")
    parts = [int(x) for x in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return int(days or 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


def process_list() -> list[dict] | None:
    try:
        out = subprocess.run(["ps", "-axo", "pid=,ppid=,etime=,%cpu=,command="],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    rows = []
    for line in out.stdout.splitlines():
        f = line.split(None, 4)
        if len(f) < 5:
            continue
        try:
            rows.append({"pid": int(f[0]), "ppid": int(f[1]), "age_s": _etime_s(f[2]),
                         "cpu": float(f[3]), "command": f[4]})
        except ValueError:
            continue
    return rows


def hog_verdict(p: dict) -> str | None:
    """Why this process is a hog, or None. Pure: the one decision point."""
    cmd = p["command"]
    words = cmd.split()
    first = os.path.basename(words[0]) if words else ""
    if first in PROTECTED_EXE or PROTECTED_ANY.search(cmd):
        return None
    if p["ppid"] == 1 and HOG_LOOP in cmd:
        return "orphaned busy loop"
    if (SNAPSHOT_DIR in cmd and p["age_s"] > SNAPSHOT_MIN_AGE_S
            and p["cpu"] > SNAPSHOT_MIN_CPU):
        return "agent-shell snapshot over 2h at over 30% CPU"
    return None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def reap_hogs(apply: bool, procs: list[dict] | None = None,
              kill=os.kill, alive=_alive, wait_s: float = 3.0) -> list[dict]:
    """TERM, then KILL after wait_s, each hog. Logs pid, age and command."""
    procs = process_list() if procs is None else procs
    if procs is None:
        print("worktree-reaper: could not list processes; no hog sweep")
        return []
    me = {os.getpid(), os.getppid()}   # never ourselves, whatever our argv says
    hits = []
    for p in procs:
        why = hog_verdict(p)
        if why is None or p["pid"] in me:
            continue
        print(f"hog: pid={p['pid']} age={p['age_s'] // 60}m cpu={p['cpu']} "
              f"({why}, {'killing' if apply else 'dry run'}) {p['command'][:160]}")
        hits.append(p)
        if not apply:
            continue
        try:
            kill(p["pid"], signal.SIGTERM)
            deadline = time.time() + wait_s
            while alive(p["pid"]) and time.time() < deadline:
                time.sleep(0.1)
            if alive(p["pid"]):
                kill(p["pid"], signal.SIGKILL)
                print(f"hog: pid={p['pid']} ignored TERM, sent KILL")
        except ProcessLookupError:
            pass
        except OSError as exc:
            print(f"hog: pid={p['pid']} not killed ({exc})")
    print(f"worktree-reaper: hogs={len(hits)} apply={apply}")
    return hits


# ASK-570: removing a worktree orphans its `~/.claude/plugins/installed_plugins.json`
# row. Claude Code writes one row per project scope and never removes it, so by
# 2026-12-15 the registry held 741 @kipi rows and 704 of them named a directory
# this job had already deleted. runtime-plugin-freshness.py counts rows, so it
# read as "the running plugins are stale" and stayed RED from August to December.
# The prune belongs to whoever deleted the directory; this job already runs daily,
# so it lives here and builds no new job (same call as the hog sweep above).
PRUNE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prune-dead-plugin-rows.py")
PRUNE_TIMEOUT_S = 120


def prune_plugin_rows(apply: bool) -> int:
    """Reconcile the @kipi registry rows: drop dead ones, refresh live stale ones.

    Both halves on purpose, and no flag suppresses the second: dropping dead
    rows alone left 13 kipi-core project rows STALE on worktrees that still
    exist (ASK-570 review, PR #1229), and nothing else in the fleet moves a
    project-scope row -- so runtime-plugin-freshness.py would have stayed RED
    the morning after the merge. test_the_reaper_does_not_opt_out_of_the_refresh
    pins that this call site keeps the refresh on.

    Never fatal: a failed run must not turn a successful reap into a failure.
    Returns its exit code, or -1 when it could not be run at all.
    """
    cmd = [sys.executable, PRUNE] + (["--apply"] if apply else [])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=PRUNE_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"worktree-reaper: plugin-row prune not run ({exc.__class__.__name__})",
              file=sys.stderr)
        return -1
    tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-1:] or [""]
    print(f"worktree-reaper: plugin-row reconcile exit {r.returncode} {tail[0][:200]}")
    return r.returncode


DEPLOYED_COPIES = os.path.join(HERE, "deployed_copies.py")


def refresh_deployed_copies(apply: bool) -> int:
    """Bring each deployed script copy (deployed-copies.json) up to this tree (ASK-7790).

    Here because this job runs from a pinned tree that kipi-job-pinned.sh has
    just advanced to origin/main, every 2 h. On 2026-12-21 two janitor merges sat
    unrun until an agent ran install-disk-janitor.sh by hand: nothing called it.
    Not in kipi-job-pinned.sh, which every pinned job runs, so one copy's
    installer cannot slow or break 28 other jobs.
    First in main(), before the reap, so a reap that crashes still refreshed.
    Never fatal, same as prune_plugin_rows. launchd-health-check.py is the
    independent check that goes red when this did not land.
    """
    cmd = [sys.executable, DEPLOYED_COPIES, "--refresh"] + ([] if apply else ["--dry"])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"worktree-reaper: deployed-copies refresh not run ({exc.__class__.__name__})",
              file=sys.stderr)
        return -1
    for line in ((r.stdout or "") + (r.stderr or "")).strip().splitlines():
        print(f"worktree-reaper: {line[:300]}")
    return r.returncode


def salvage_only(wt: str, cfg: dict) -> int:
    """Save one tree's work, logged, and never remove it.

    linear-worker.sh calls this before it re-cuts a tree whose commits diverged from its
    PR's head (ASK-7759 wave 4: chief ASK-7576 was skipped on every tick with "the tree
    holds 2 commit(s) that exist nowhere else", and nothing took that state). It writes
    what a removal writes, so the re-cut loses nothing. It asks nothing about the tree's
    git folder, which a re-cut leaves alone. Prints the record as JSON and exits 0, or
    "not salvaged: <why>" and exits 1.
    """
    wt = os.path.realpath(wt)
    fd = None
    try:
        bad = _not_a_tree(wt)
        if bad:
            raise Keep(bad)
        gitdir, head = _git_bytes(wt, "rev-parse", "--absolute-git-dir", "HEAD").decode().splitlines()[:2]
        fd = _sole(gitdir)
        repo = Repo(_common_dir(wt))
        rec = _record(wt, repo, cfg, head, time.strftime("%Y%m%dT%H%M%S"))
        seen, save = _unheld(wt, repo, *_held_ids(wt, repo, head, _walk(wt, repo, own_tree=True)),
                             own_tree=True)
        if save:
            _open_place(wt, cfg, sum(seen[rel].st_size for rel in save))
        if _staged(wt):
            rec["commit"] = _index_commit(wt, gitdir, head)
        rec["ref"], rec["bundle"] = _save_commits(wt, repo, cfg, rec["commit"], rec["head"])
        rec["files_tar"] = _save_files(wt, cfg, seen, save, "tree")
        rec["deleted"] = _deleted(wt, seen)
        rec.update(removed=False, by="linear-worker.sh re-cut")
        if not _log_salvage(rec):
            raise Keep(f"{NOWHERE}: {SALVAGE_LOG} could not be written")
    except (Keep, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"not salvaged: {exc}")
        return 1
    finally:
        if fd is not None:
            os.close(fd)
    print(json.dumps(rec))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="remove (default: dry run)")
    ap.add_argument("--config", help="path to worktree-reaper.json")
    ap.add_argument("--salvage-only", metavar="TREE",
                    help="save one tree to a ref and a verified bundle and keep it (linear-worker.sh)")
    args = ap.parse_args(argv)
    if args.salvage_only:
        return salvage_only(args.salvage_only, load_config(args.config))
    refresh_deployed_copies(args.apply)
    reap_hogs(args.apply)
    cfg = load_config(args.config)
    result = run(cfg, args.apply)
    prune_plugin_rows(args.apply)
    # ASK-7790: done well short of planned is red even with no FAILED row, so a
    # run that meant to free 13 trees and freed 1 never reads as a green job.
    planned = result.get("planned", 0)
    short = planned and len(result.get("removed", [])) * 2 < planned
    # A blind run judged nothing (no process list, or a plist it could not read).
    # planned is 0 then, so only the exit code tells it from "nothing to do".
    return 1 if (result["failed"] or short or result.get("unread")
                 or result.get("blind") or cfg.get("_config_unread")) else 0


if __name__ == "__main__":
    sys.exit(main())
