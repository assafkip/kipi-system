#!/usr/bin/env python3
"""Remove finished agent worktrees, and alarm when the disk is low (ASK-2882).

THE SCAR, 2026-10-22 about 14:20 PT. The Data volume reached 0 bytes free. Every
shell, agent and launchd write failed with ENOSPC. ~/projects/_wt held 14 GB:
about 35 consulting worktrees at ~390 MB each, most for PRs merged days before.
Agents create worktrees and nothing ever removed them.

WHAT "FINISHED" MEANS. A worktree is removed only when ALL of these hold:
  - it is a linked worktree git lists for a repo under repo_homes, or a lost
    folder git no longer lists (candidates()), never a primary checkout;
  - no `git worktree lock` holds it (a closed ticket, a merged or closed PR or
    `lock_stale_days` ends one), and no live pr-review-agent.sh holds `<tree>.lock`;
  - no process works in it or holds a file in it open;
  - nothing in it was written for the wait its state names: `min_idle_hours` when
    it is on origin's default branch or its PR is merged, the wait a closed PR has
    always had, or `open_pr_idle_hours` for an open PR that is otherwise finished.
    A merged PR waits 0 when free disk is under `short_wait_below_gb`. An "already
    on main" tree keeps `min_idle_hours` at any free space. A closed ticket or a merged
    PR waits `finished_idle_hours`, a half done git operation 24 hours. A live or
    unreadable lane marker keeps every tree. This wait stands in front of every removal;
  - its HEAD is already on origin's default branch, OR a GitHub PR for its
    branch or HEAD is merged or closed and no PR for it is open, OR its PR is OPEN
    and the tree is clean (run litter allowed), its HEAD is on a remote-tracking
    branch of origin, its ask-<n> ticket is in the branch or folder name, and no
    lane marker for that ticket is live. A review tree
    (review-trees/<owner>_<repo>__pr-<N>) is matched by the N in its name, and an open
    PR does not hold it: the reviewer makes it again;
  - THE PROOF passes: every file in it is HEAD's own at that path, or the main
    checkout's, or saved, and GitHub serves HEAD or a ref here holds it.
Anything else is kept, and the log says why. A PR lookup that FAILED keeps the
tree as "PR lookup failed" and is counted in the summary line, never read as
"no PR found" (ASK-4390).

NEVER rm. Removal is `git worktree remove`, and no branch is ever deleted. --force is
used only when git calls the tree dirty, after the save and a second look at the whole
tree. A review tree is also CLAIMED through pr-review-agent.sh's own lock protocol before
it is removed (_claim_review_tree). If the open-file census cannot be taken (lsof fails),
nothing is removed that run.

THE SAVE (ASK-6174, ASK-7790) is off unless the config names `salvage_dir`. A tree that is
dirty, or unmerged with no PR, goes too once nothing in it was written for
`salvage_idle_hours`, no PR for it is open, it is not locked or in use, and it matches no
`salvage_exclude` glob. HEAD, the index and the commits only the tree names go to one ref,
refs/kipi-salvage/<name>, with a bundle as a second copy. Files go to an archive read back
by bytes. salvage.jsonl gets one row. A save is never deleted here.
When salvage_dir fails a 15s write probe (TCC under launchd, ASK-6433) or is not
mounted, saves go to `salvage_fallback_dir` on the internal disk. The probe writes and
removes one file even in a dry run, so a dry run reports the target --apply would use. The
one stop on a save is the fleet's disk floor, `refuse_worktree_below_gb`, and only when the
save writes more than the removal gives back on that disk.
To restore: `git worktree add --detach <path> <commit>` with the row's commit, remove what
the row lists as deleted (where it is there) and each folder that leaves empty, then
`python3 -c "import sys, tarfile; t = tarfile.open(sys.argv[1]);
t.extraction_filter = lambda m, _: m; t.extractall(sys.argv[2])" <files_tar> <path>`
(macOS tar drops `._` files, and `python3 -m tarfile` stops at the absolute link in
every venv).

ACCEPTED LIMITS (ASK-7790, each decided; .prd-os/issues/ASK-7790.md has the reasons).
Not looked for: links, hooks, scripts and settings elsewhere that point into a tree; a bare
repo inside one. Not saved: empty folders, extended attributes, and the note that git was
told not to look at a file. Kept, with a line: a tree with a file whose NAME looks like a
secret's and that neither HEAD nor the main checkout has.

Dry run by default. `--apply` removes. The launchd job (com.kipi.worktree-reaper)
runs with --apply every 30 minutes. With free disk at or above
`short_wait_below_gb`, a full run starts at most every 25 minutes; under it, every
start is a full run (ASK-7562). After the pass, free space under `alarm_below_gb`
prints one ALARM line and the kept list to the log. It files no ticket (ASK-7790
ruling).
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
from contextlib import contextmanager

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
    # ASK-7562: run receipts and gate records. They are run litter too, and
    # Proof still saves them before the tree goes.
    ".prd-os/receipts.d/*.jsonl", ".prd-os/gates.d/*.jsonl",
]
DEFAULTS = {"repo_homes": [], "lost_homes": [], "pinned": [],
            "launch_agents": "~/Library/LaunchAgents",
            "min_idle_hours": 1, "alarm_below_gb": 10,
            # ASK-7562: an open PR can be finished too, and a low disk shortens
            # only a merged PR's wait. The last-run stamp spaces full runs out.
            "open_pr_idle_hours": 2, "short_wait_below_gb": 8,
            "last_run_stamp": "~/.config/kipi/worktree-reaper-last-run",
            "refuse_worktree_below_gb": 5, "litter_paths": LITTER_PATHS,
            # ASK-7790: the alarm ticket points here for every kept tree by size.
            "kept_report": "~/.config/kipi/worktree-reaper-kept.txt",
            # ASK-7790: archived orphans, read by disk_janitor.py rule reaper-orphans.
            "orphan_manifest": "~/.config/kipi/worktree-orphans.jsonl",
            "lock_stale_days": 1, "finished_idle_hours": 0.5, "held_until": {}}
LOOKUP_FAILED = "PR lookup failed"
COMMIT_LOOKUP_FAILED = "commit lookup failed"
PLISTS_UNREAD = "launchd plists could not be read"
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
SALVAGEABLE = (DIRTY, NO_PR)
INNER_REPO = "another git repo sits inside it"
UNFINISHED = "its git folder holds work git has not finished"
NOWHERE = "nowhere to save it"
TOUCHED = "touched "
CHANGED = "the tree changed during salvage"
NO_GIT_FILE = "git cannot read it: its .git file is gone and the folder is still here"
NOT_LISTED = "a copy or a moved tree: its repo does not list this folder"
# A second builder's own copy of a tree: 4 of them read as NO EXIT while they ran (2026-12-26).
BUILDER_BOX = "a builder's temp copy, deleted when it ends"
SECRET = "is a secret file that is not HEAD's and not the main checkout's; it is never archived"
# lsof writes a backslash, a tab and (with no locale, as under launchd) an accented letter
# as an escape code. A tree with one in its path read as free while a process worked in it.
PLAIN_PATH = re.compile(r"[ -\[\]-~]+")
ODD_PATH = "its path has a character lsof does not print as it is, so nobody can say it is free"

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
# A guard is the claim's critical section before the claim file exists. A lock
# or guard being taken ends on the next run. An unreadable claim file is not
# listed here on purpose: it stays NO EXIT, because somebody has to look at it.
CLAIM_BUSY = "a worker claim is being taken"
KEEP_EXITS = (
    (TOUCHED, "idle wait ends"),
    ("a PR for it is open", PR_CLOSER),
    ("a live claim by ", "its holder exits"),
    (CLAIM_BUSY, "next run retries"),
    ("lane marker:", "the marker expires, or its lane ends it"),
    ("locked by git worktree lock", "its ticket closes, its PR closes, or lock_stale_days"),
    ("held by name until ", "its line in held_until: a date, or a decision"),
    ("locked or in use", "the process ends"),
    ("a process is working in it", "the process ends"),
    (LOCK_HELD, "the review run ends"),
    ("review lock could not be taken", "next run retries"),
    (LOOKUP_FAILED, "next run retries the lookup"),
    (COMMIT_LOOKUP_FAILED, "next run retries the lookup"),
    (PLISTS_UNREAD, "next run retries"),
    ("process census failed", "next run retries"),
    ("check failed", "next run retries"),
    (CHANGED, "next run salvages again"),
    ("disk_janitor.py rule reaper-orphans deletes it", "disk_janitor.py rule reaper-orphans"),
    (BUILDER_BOX, "its builder, or disk_janitor.py rule opencode-tmp"),
    ("gone before it was read", "nothing: the tree no longer exists"),
    (NOWHERE, "next run retries, and this run exits 1"),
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
MISSING = "the folder was missing when the run began, and git still lists it"
MOVED = "its repo moved or is gone: `git worktree repair` in that repo brings it back"


def keep_exit(why: str) -> str | None:
    """What ends this keep, or None when nothing does (the tree is reported)."""
    for marker, ends in KEEP_EXITS:
        if marker in why:
            return ends
    if re.match(r"^PR #[0-9]+ is open", why):
        return PR_CLOSER
    return None
# Appended to the reason of a tree whose only changes are run litter. Such a tree
# counts as finished. The litter is saved with everything else that is not HEAD's.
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


def _git(cwd: str, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True,
                          timeout=timeout)


def candidates(cfg: dict, unread: list[str] | None = None,
               listed: set | None = None) -> list[str]:
    """Every linked tree git lists for a repo under repo_homes, plus each folder under
    lost_homes whose `.git` file names one of those repos.

    ASK-7790: roots was a list of 23 names agents had used, extended five times, and it
    matched 26 of 97 trees. Git's own list is a fact about a tree and a name is not.
    `unread` collects what could not be read, so the run never takes that for "no
    trees". `listed` collects the trees git lists."""
    unread = [] if unread is None else unread
    listed = set() if listed is None else listed
    repos: set = set()
    for home in cfg.get("repo_homes") or []:
        root = os.path.realpath(os.path.expanduser(home))
        if not os.path.isdir(root):
            unread.append(root)
        repos.update(_walk_homes(root, "dir", unread))
    for repo in sorted(repos):
        listed.update(_repo_worktrees(repo, unread))
    lost = {wt for entry in cfg.get("lost_homes") or []
            for home in glob.glob(os.path.expanduser(entry))
            for wt in _walk_homes(home, "file", unread) if _lost_repo(wt, cfg)}
    return sorted(listed | lost)


def _walk_homes(home: str, want: str, unread: list[str]) -> list[str]:
    """Folders at or under home whose own `.git` is a folder (want "dir": a primary
    checkout) or a file (want "file": a linked tree). Real paths, sorted.

    It goes into a primary, because client repos sit inside consulting, and stops at a
    linked tree. What it cannot list goes to `unread`, unless it vanished or another user
    owns it: /private/tmp always has some, and they would turn every run red."""
    found = []

    def shut(exc: OSError) -> None:
        try:
            if os.lstat(exc.filename).st_uid == os.getuid():
                unread.append(exc.filename)
        except FileNotFoundError:
            pass

    for root, dirs, _ in os.walk(home, onerror=shut):
        try:
            mode = os.lstat(os.path.join(root, ".git")).st_mode
        except OSError:
            mode = 0
        if (stat.S_ISDIR if want == "dir" else stat.S_ISREG)(mode):
            found.append(os.path.realpath(root))
        dirs[:] = [] if mode and not stat.S_ISDIR(mode) else [d for d in dirs if d not in WALK_SKIP]
    return sorted(found)


def _repo_worktrees(repo: str, unread: list[str]) -> list[str]:
    """The linked trees one repo lists. The first row is the primary, so it is left out.
    --git-dir is explicit: with a broken .git git walks up and answers for a parent repo.
    A failed or slow answer is unread, never an empty list."""
    try:
        r = subprocess.run(
            ["git", "-C", repo, "--git-dir=" + os.path.join(repo, ".git"),
             "worktree", "list", "--porcelain", "-z"], capture_output=True, timeout=60)
        if r.returncode == 0:
            return [os.path.realpath(row[len("worktree "):]) for row in _names(r.stdout)
                    if row.startswith("worktree ")][1:]
    except (OSError, subprocess.TimeoutExpired):
        pass
    unread.append(repo)
    return []


def _lost_repo(wt: str, cfg: dict) -> str | None:
    """The fleet repo a tree's `.git` file points into, or None. Only
    `<repo>/.git/worktrees/<id>` counts, so a submodule is no tree."""
    try:
        with open(os.path.join(wt, ".git"), encoding="utf-8", errors="replace") as fh:
            line = fh.readline().strip()
    except OSError:
        return None
    m = re.fullmatch(r"(.+)/\.git/worktrees/[^/]+",
                     os.path.realpath(os.path.join(wt, line.partition("gitdir: ")[2])))
    homes = [os.path.realpath(os.path.expanduser(h)) for h in cfg.get("repo_homes") or []]
    return m.group(1) if m and any((m.group(1) + os.sep).startswith(h + os.sep) for h in homes) else None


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
    """The written pin that matches this tree or a folder above it, or None."""
    above = _folder_ids([wt])
    if any(_folder_id(hit) in above for pattern in cfg.get("pinned") or []
           for hit in glob.glob(os.path.expanduser(pattern))):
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


def read_plists(cfg: dict) -> tuple[str, list[str]]:
    """(every path the launch agents name, one per line; the plists not read).

    No such folder is no path, and a link to a file that is gone starts nothing. Any other
    failure may hide a live job's checkout, so run() then removes nothing and goes red: a
    0-byte plist once stopped every removal while the run exited 0 (PR #1505 round 1).
    disk_janitor.py reads this and pinned_why() too."""
    folder = os.path.expanduser(cfg.get("launch_agents") or "~/Library/LaunchAgents")
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".plist"))
    except FileNotFoundError:
        return "", []
    except OSError:
        return "", [folder]
    paths, bad = [], []
    for name in names:
        try:
            with open(os.path.join(folder, name), "rb") as fh:
                paths += _plist_paths(fh.read())
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            bad.append(os.path.join(folder, name))
    return "\n".join(paths), bad


def pinned_why(wt: str, cfg: dict, plists: str) -> str | None:
    """Why this tree is pinned, or None: a written pattern, or a launchd plist that names
    it or a path in it. By identity, so new-runner-2 does not pin new-runner."""
    why = _pattern_pin(wt, cfg)
    if why:
        return why
    return "a launchd plist names it" if _folder_id(wt) in _named_folders(plists) else None


def held_dirs() -> frozenset | None:
    """The identity of every folder another process works in or holds open.
    None when the census fails. It used to read working directories only, so a tree
    whose log a process elsewhere was still writing read as free. This process is
    left out: save_and_remove holds the tree's own folder lock, and the reaper's
    own descriptor is not a worker in the tree."""
    try:
        out = subprocess.run(["lsof", "-n", "-P", "-w", "-Fpn"], capture_output=True,
                             encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    me = os.getpid()
    paths, pid = set(), None
    for line in out.stdout.splitlines():
        if line.startswith("p"):
            try:
                pid = int(line[1:])
            except ValueError:
                pid = None
        elif line.startswith("n/") and pid != me:
            paths.add(line[1:])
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
        pass
    return not _started_after(pid, lock), text


def _started_after(pid: int, lock: str) -> bool:
    """linear-claim.py's answer, or False: without it the lock stands."""
    try:
        spec = importlib.util.spec_from_file_location(
            "linear_claim_for_reaper", os.path.join(HERE, "linear-claim.py"))
        claim = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = claim
        spec.loader.exec_module(claim)
        return claim.started_after(pid, lock)
    except Exception:
        return False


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


def _slug(url: str) -> str | None:
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url.strip())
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
        self._on_github: dict = {}

    def default_ref(self) -> str | None:
        if self._default is None:
            # NO FETCH. The first live dry run fetched every repo and one fetch
            # wrote a 2.2 GB pack while the disk had 2 GB free (2026-10-23).
            # A stale origin ref only keeps more trees; the PR lookup covers merges.
            r = _git(self.primary, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
            ref = r.stdout.strip() if r.returncode == 0 else ""
            if not ref:
                for guess in ("origin/main", "origin/master"):
                    if _git(self.primary, "rev-parse", "--verify", "-q", guess).returncode == 0:
                        ref = guess
                        break
            self._default = ref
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
        lookup failed (None). Asked once per commit and run."""
        slug = self.slug()
        if not slug:
            return False
        if sha in self._on_github:
            return self._on_github[sha]
        self._on_github[sha] = None
        try:
            out = subprocess.run(["gh", "api", f"repos/{slug}/commits/{sha}", "--jq", ".sha"],
                                 capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        # 404: no such repo or commit. 422: "No commit found for SHA". Anything
        # else (TLS, auth, rate limit) is a failed lookup, not an answer.
        err = out.stderr or ""
        if out.returncode == 0 and out.stdout.strip() == sha:
            self._on_github[sha] = True
        elif out.returncode != 0 and ("HTTP 404" in err or "HTTP 422" in err):
            self._on_github[sha] = False
        return self._on_github[sha]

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


def verdict(wt: str, repos: dict, held: frozenset, cfg: dict, now: float,
            low_disk: bool = False) -> tuple[bool, str]:
    """(finished?, reason). Every keep names the check that kept it. A finished tree
    still has to pass Proof, which holds the idle wait and what it may lose.
    low_disk is free space under short_wait_below_gb (ASK-7562)."""
    # Before any git call: with no `.git` file here git answers for the repo AROUND the
    # folder. A half-removed tree under .claude/worktrees read as its own primary, and a
    # salvage of it bundled the primary's edits on every run (PR 1503 review).
    if not os.path.isfile(os.path.join(wt, ".git")):
        return False, NO_GIT_FILE if os.path.lexists(wt) else GONE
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
        if not os.path.isfile(os.path.join(wt, ".git")):
            return False, NO_GIT_FILE
        gd = _orphan_gitdir(wt)
        if gd:
            return False, f"{ORPHAN}: its git dir {gd} is gone"
        said = (r.stderr or "").strip().splitlines()
        return False, f"git cannot read it: {said[0] if said else 'git printed nothing'}"
    gitdir, common, head = r.stdout.splitlines()[:3]
    common = os.path.realpath(os.path.join(wt, common))
    # Status runs without optional locks: a plain `git status` rewrites the index,
    # and every tree then read as touched seconds ago (dry run 2026-10-23: 50 trees).
    st = _git(wt, "--no-optional-locks", "status", "--porcelain")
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
    if _review_lock_held(wt):
        return False, LOCK_HELD
    if _in_use(wt, held):
        return False, "a process is working in it"
    repo = repos.setdefault(common, Repo(common))
    ref = repo.default_ref()
    tail = LITTER_SUFFIX if litter else ""
    on_default = bool(ref and _git(
        wt, "merge-base", "--is-ancestor", head, ref).returncode == 0)
    if on_default:
        mine = _tree_prs(wt, repo, head)
        if mine is None:
            if low_disk:
                # A new lane on main and a merged PR look the same on disk, so
                # the low-disk shortcut needs the PR answer.
                return False, LOOKUP_FAILED
            return True, f"already on {ref}{tail}"
        if not mine:
            return True, f"already on {ref}{tail}"
        if not any(p.get("state") == "OPEN" for p in mine):
            if low_disk:
                merged_ = [p for p in mine if p.get("state") == "MERGED"]
                if merged_:
                    # ASK-7562: the PR says finished work, not a new lane.
                    return True, (f"PR #{merged_[0].get('number')} merged; "
                                  f"already on {ref}{tail}")
            return True, f"already on {ref}{tail}"
    else:
        mine = _tree_prs(wt, repo, head)
        if mine is None:
            return False, LOOKUP_FAILED
        if not mine:
            return False, NO_PR
    open_ = [p for p in mine if p.get("state") == "OPEN"]
    if open_ and repo.review_pr(wt) is not None:
        # The reviewer makes its tree again. Kept for the open PR, these filled the disk
        # until the reviewer could not make a new one (2026-12-23).
        return True, f"PR #{open_[0].get('number')} is open, its review tree is made again{tail}"
    if open_:
        # ASK-7562. An open PR is no longer a forever keep: a finished tree may go
        # when its work is on origin, its ticket lane is quiet, and it has been
        # idle for open_pr_idle_hours. The branch and the PR are left alone.
        n = open_[0].get("number")
        base = f"PR #{n} is open{_open_for(open_[0], now)}"
        missing = []
        wait = cfg.get("open_pr_idle_hours", 2)
        idle = _idle_hours(gitdir, now)
        if idle < wait:
            missing.append(f"{TOUCHED}{max(0.0, idle):.1f}h ago, waits {wait}h")
        if not _on_origin_branch(wt, head):
            missing.append("not pushed to origin")
        try:
            ids, marks = _lane_marks(wt)
            if not ids:
                missing.append("no ticket id found")
            missing.extend(marks)
        except Exception as exc:
            # no answer from the lane reader is a keep, never "no lane mark".
            missing.append(f"lane mark could not be read ({type(exc).__name__})")
        if missing:
            return False, base + tail + "; " + "; ".join(missing)
        return True, base + tail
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


# ASK-7562. An open PR's tree may go only when its ticket is quiet: every id in
# the folder and branch is asked, because a lane can be marked on either one.
OPEN_TICKET_RE = re.compile(r"(?:^|[^a-z0-9])ask-?([0-9]{1,6})(?![0-9])", re.I)


def ticket_ids(wt: str) -> list[str]:
    """Every ask-<n> named by the folder or branch, as lane_marker identifiers."""
    names = [os.path.basename(wt)]
    b = _git(wt, "symbolic-ref", "--short", "-q", "HEAD")
    if b.returncode == 0:
        names.append(b.stdout.strip())
    found = []
    for name in names:
        for m in OPEN_TICKET_RE.finditer(name):
            ident = f"ASK-{int(m.group(1))}"
            if ident not in found:
                found.append(ident)
    return found


def _linear_sync():
    """linear-sync.py, loaded here so the fleet has one lane and claim reader."""
    spec = importlib.util.spec_from_file_location(
        "kipi_linear_sync_reaper", os.path.join(HERE, "linear-sync.py"))
    ls = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ls)
    return ls


def lane_marker(identifier: str) -> str:
    """linear-sync.py's lane_marker(), loaded here so the fleet has one reader."""
    return _linear_sync().lane_marker(identifier)


def claim_file_live(path: str) -> str:
    """linear-sync.py's live_claim_file(): the one worker-claim liveness rule."""
    return _linear_sync().live_claim_file(path)


_CLAIM_MODULE = None


def _claims():
    """linear-claim.py, loaded once: its claims_path() and folder lock are the
    ones a worker uses in a tree, not the reaper's own working directory."""
    global _CLAIM_MODULE
    if _CLAIM_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "linear_claim_for_reaper_lock", os.path.join(HERE, "linear-claim.py"))
        claim = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = claim
        spec.loader.exec_module(claim)
        _CLAIM_MODULE = claim
    return _CLAIM_MODULE


def _tree_claim_path(wt: str) -> str:
    """The claim file for this tree, after checking its folder is the tree root."""
    path = _claims().claims_path(wt)
    folder = os.path.dirname(path) or "."
    if os.path.realpath(folder) != os.path.realpath(wt):
        raise Keep("worker claim file is not at the tree's root")
    return path


def _guard_held(guard: str) -> bool:
    """True while somebody may be inside the claim's critical section. A guard whose
    writer is dead is debris, by linear-claim.py's own rule: kept as a hold it would
    keep a finished tree for good, because no next claim comes to clear it."""
    if not os.path.lexists(guard):
        return False
    try:
        with open(guard, encoding="utf-8") as fh:
            holder = int(fh.read().split(":")[0])
    except (OSError, ValueError):
        return True     # half written or unreadable: somebody may be writing it
    claims = _claims()
    return claims._pid_alive(holder) and not claims.started_after(holder, guard)


@contextmanager
def _tree_claim_lock(wt: str):
    """The worker claim's own folder flock, held over the last checks and remove.

    This is linear-claim.py's _CriticalSection lock (folder_lock), taken without
    waiting: a busy lock or one that cannot be opened keeps the tree.
    """
    claim = _tree_claim_path(wt)
    lock = _claims().folder_lock(os.path.dirname(claim) or ".")
    try:
        lock.__enter__()
    except BlockingIOError:
        raise Keep(f"{CLAIM_BUSY} (the folder lock is busy)") from None
    except OSError as exc:
        raise Keep(f"{CLAIM_BUSY} (the folder lock could not be taken: {exc})") from exc
    try:
        yield claim
    finally:
        lock.__exit__(None, None, None)


def _lane_marks(wt: str) -> tuple[list[str], list[str]]:
    """(the ticket ids asked, every live or unreadable lane mark). ASK-7562:
    an exception is a keep, never an empty answer."""
    ids = ticket_ids(wt)
    marks = []
    for ident in ids:
        try:
            mark = lane_marker(ident)
        except Exception as exc:
            marks.append(f"lane mark for {ident} could not be read ({type(exc).__name__})")
            continue
        if mark:
            marks.append(mark)
    return ids, marks


def _on_origin_branch(wt: str, head: str) -> bool:
    """True when a remote-tracking branch of origin contains HEAD."""
    r = _git(wt, "for-each-ref", "--contains", head, "--format=%(refname)",
             "refs/remotes/origin")
    if r.returncode != 0:
        return False
    return any(line.strip() and not line.rstrip().endswith("/HEAD")
               for line in r.stdout.splitlines())


def _tree_state(wt: str, repos: dict) -> tuple[bool, str | None]:
    """(finished on the default branch?, its PR's state), as values. run() used to read them
    out of the reason, and the reason of a dirty tree names no PR (PR 1778 review).
    "REVIEW" is the reviewer's own tree of an open PR: it is made again."""
    common = _common_dir(wt)
    repo = repos.setdefault(common, Repo(common))
    head, ref = _git(wt, "rev-parse", "HEAD").stdout.strip(), repo.default_ref()
    found = {p.get("state") for p in _tree_prs(wt, repo, head) or []}
    state = next((s for s in ("OPEN", "MERGED", "CLOSED") if s in found), None)
    if state == "OPEN":
        return False, "OPEN" if repo.review_pr(wt) is None else "REVIEW"
    return bool(ref and _git(wt, "merge-base", "--is-ancestor", head, ref).returncode == 0), state


# min_idle_hours was 6 before ASK-7562. Only a merged PR and an already-on-main
# tree get the new shorter wait; everything that used the old formula keeps it.
OLD_MIN_IDLE_HOURS = 6


def _lock_hold(wt: str, pr: str | None, closed: str | None, cfg: dict, now: float) -> str | None:
    """Why a `git worktree lock` still holds this tree, or None. A lock names no owner and
    no end: on 2026-12-26 lanes that ended days before held 22 trees, 1.2 GB. A lane that
    works has a lane mark, so a lock ends with the ticket, the PR or lock_stale_days."""
    gitdir = _git_bytes(wt, "rev-parse", "--absolute-git-dir").decode().strip()
    if (not _locked(gitdir) or closed or pr in ("MERGED", "CLOSED")
            or _stale_lock_days(gitdir, cfg, now) is not None):
        return None
    return "locked by git worktree lock"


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
    nums = {}
    for wt in trees:
        try:
            nums[wt] = ticket_num(wt)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            continue     # one slow git call ended the run before any removal (PR #1505)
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
    if _review_lock_held(wt) or _in_use(wt, held):
        return False, f"{why}; locked or in use"
    mine = _tree_prs(wt, repo, head)
    if mine is None:
        return False, LOOKUP_FAILED
    if any(p.get("state") == "OPEN" for p in mine) and repo.review_pr(wt) is None:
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


# ---- The proof: a tree goes only when every file in it is somewhere else (ASK-7790) ----
#
# SCAR, 2026-12-22 and 12-23, PR #1505. First this was a list of known hazards, one question
# to git per hazard, and one review found sixteen states nobody had asked about. Then it
# asked whether each byte was held ANYWHERE, and every place a byte can be (a remote, a
# pack, an old commit under another name) needed a rule of its own. Three reviews found 27
# edges of those rules. So now each file is compared with one named copy, HEAD's at the
# same path, and what is not equal is saved. The walk, the hash and the archive are
# disk_janitor.py's.
class Keep(Exception):
    """Why this tree stays. The text is the reason in the log."""


_JANITOR = None
_NAMED: dict = {}     # the last plist text -> the folders it names


def _janitor():
    """disk_janitor.py, which owns the walk, the hash and the archive. Loaded on first
    use, because it loads this file the same way to ask where a save goes."""
    global _JANITOR
    if _JANITOR is None:
        spec = importlib.util.spec_from_file_location(
            "disk_janitor_for_reaper", os.path.join(HERE, "disk_janitor.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _JANITOR = mod
    return _JANITOR


# What git itself leaves in a finished tree's git folder. Any other name is saved with the
# tree. It used to keep the tree for good, and our own hooks write there: 10 trees, 1.3 GB
# on 2026-12-26. GIT_BUSY is a git operation left half done: it waits a day, then it is
# saved too. modules/ holds a submodule's commits and still keeps the tree.
GIT_DIR_KNOWN = {"HEAD", "index", "gitdir", "commondir", "locked", "logs", "refs", "info",
                 "ORIG_HEAD", "FETCH_HEAD", "REBASE_HEAD", "COMMIT_EDITMSG", "MERGE_RR",
                 "AUTO_MERGE", "config.worktree", "runner-exclude"}
GIT_BUSY = {"MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge",
            "rebase-apply", "sequencer"}
UNFINISHED_IDLE_HOURS = 24
OBJECT_ID = re.compile(r"\b(?:[0-9a-f]{64}|[0-9a-f]{40})\b")
# `pick 1a2b3c4 subject`: a cherry-pick of several commits writes short ids.
TODO_ID = re.compile(r"^\s*[a-z]+(?:\s+-[Cc])?\s+([0-9a-f]{7,64})\b")
PRS_MAX = 1000          # what one `gh pr list` returns at most


def _git_bytes(cwd: str, *args: str, stdin: bytes | None = None, env: dict | None = None) -> bytes:
    """stdout, or Keep. A git call that failed is never an empty answer. No optional
    locks, because `git status` writes the index back and the proof then failed on its
    own write. No replace refs, because they show another commit under this one's id."""
    try:
        r = subprocess.run(["git", "--no-replace-objects", "--no-optional-locks", "-C", cwd, *args],
                           input=stdin, env=env, capture_output=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise Keep(f"check failed (git {args[0]} timed out)") from None
    if r.returncode != 0:
        said = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Keep(f"check failed (git {args[0]} exit {r.returncode}: "
                   f"{said[0][:160] if said else 'no output'})")
    return r.stdout


def _names(out: bytes) -> list[str]:
    return [os.fsdecode(p) for p in out.split(b"\0") if p]


def _wait(gitdir: str | None, seen: dict, now: float, wait: float, prefix: str = "") -> None:
    """In front of EVERY removal. A merged tree used to skip it, so a lane that went on
    working after its PR merged could lose its tree in minutes. ctime, because every write
    moves it, and so do mv, cp -p, tar and rsync, which keep an old mtime."""
    stamps = [(now - st.st_ctime) / 3600 for st in seen.values()]
    idle = min(stamps + [_idle_hours(gitdir, now) if gitdir else float("inf")])
    if idle < wait:
        raise Keep(f"{prefix}{TOUCHED}{max(0.0, idle):.1f}h ago, waits {wait}h")


def _lost_commits(gitdir: str, head: str, repo: Repo, saved: dict) -> list[str]:
    """The commits only this tree's git folder names: a detached commit left behind by a
    checkout, or the first half of an amend. They go into the salvage commit as parents.

    `^{}` makes a tag answer for the commit behind it. A private ref to a file or folder
    keeps the tree, because no walk of commits finds it. --glob=* and not --all: --all
    also counts every linked tree's own HEAD, and this tree's goes with the tree.

    `saved` is every other file of the git folder that is saved. A stopped rebase names its
    autostash, uncommitted work, only in such a file (PR 1778 review)."""
    made, fetched = [], [os.path.join(gitdir, "FETCH_HEAD")]
    for folder in ("logs", "refs"):
        for root, _dirs, files in os.walk(os.path.join(gitdir, folder)):
            made.extend(os.path.join(root, name) for name in files)
    made += [os.path.join(gitdir, name) for name in os.listdir(gitdir)
             if name.endswith("_HEAD") and name != "FETCH_HEAD"]
    # A tracking ref only says that GitHub had the commit once: its branch can be gone
    # there, and the next prune takes the last name here. The default branch stays.
    # FETCH_HEAD lists every branch of GitHub (114 in one tree), so for that file a
    # tracking ref counts.
    held = [ref for ref in (head, repo.default_ref()) if ref]
    but = ("--exclude=refs/remotes/*", "--exclude=refs/prefetch/*")
    odd = [os.path.join(gitdir, rel) for rel in saved]
    return sorted(set(_unnamed(made, held, repo.primary, *but))
                  | set(_unnamed(odd, held, repo.primary, *but, saved=True))
                  | set(_unnamed(fetched, held, repo.primary)))


def _unnamed(paths: list[str], held: list[str], primary: str, *but: str,
             saved: bool = False) -> list[str]:
    """The commits these files name that neither held nor a ref leads to. A saved file can
    be a hook's own notes, so an id in it that is no commit counts for nothing."""
    ids = set()
    for path in filter(os.path.isfile, paths):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                ids.update(OBJECT_ID.findall(line.split("\t", 1)[0]))
                if saved:
                    ids.update(TODO_ID.findall(line))
    peel = "^{commit}" if saved else "^{}"
    stdin = "".join(f"{oid}{peel}\n" for oid in sorted(ids) if oid.strip("0")).encode()
    if not stdin:
        return []
    commits = set()
    out = _git_bytes(primary, "cat-file", "--batch-check", stdin=stdin)
    for line in out.decode("ascii", "replace").splitlines():
        if line.endswith("missing"):
            continue
        oid, kind = line.split()[:2]
        if kind != "commit":
            raise Keep(f"{UNFINISHED}: a private ref to a file, {oid[:12]}")
        commits.add(oid)
    if not commits:
        return []
    lost = set(_git_bytes(primary, "rev-list", *sorted(commits), "--not", *held, *but,
                          "--glob=*").decode("ascii", "replace").split())
    return sorted(commits & lost)


def _walk(wt: str) -> dict:
    """{path: lstat} of every file in the tree, or Keep: something in it is unreadable,
    locked or on another volume, or another repo or tree sits inside. That one's side
    branches, stashes and edits are invisible to this tree's git."""
    seen = _ask("entries", wt)
    for rel in seen:
        if ".git" in rel.lower().split(os.sep)[1:]:
            raise Keep(f"{INNER_REPO}: {rel}")
    return seen


def _git_files(gitdir: str) -> dict:
    """{path: its stat} of the tree's own git folder. Not entries(): that one refuses a
    git folder whose worktree is outside it, which is what each of these is."""
    found = {}
    for root, _, files in os.walk(gitdir):
        for path in (os.path.join(root, name) for name in files):
            st = os.lstat(path)
            found[path] = (st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return found


class Proof:
    """What was proven about one tree, to compare with it again just before it goes.
    `wait` None is --salvage-only, where the tree stays."""

    def __init__(self, wt: str, repo: Repo, now: float, wait: float | None):
        self.gitdir, self.head = _git_bytes(
            wt, "rev-parse", "--absolute-git-dir", "HEAD").decode().splitlines()[:2]
        self.git_seen = _git_files(self.gitdir)
        self.seen = _walk(wt)
        if wait is not None:
            _wait(self.gitdir, self.seen, now, wait)
        odd = sorted(set(os.listdir(self.gitdir)) - GIT_DIR_KNOWN)
        if "modules" in odd:
            raise Keep(f"{UNFINISHED}: modules")
        status = [(row[:2], row[3:]) for row in _names(_git_bytes(
            wt, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=normal",
            "--ignore-submodules=none"))]
        # A stash pop in conflict leaves no MERGE_HEAD, only these states.
        conflicts = [f"{path} is in conflict" for state, path in status
                     if "U" in state or state in ("AA", "DD")]
        odd += conflicts
        busy = sorted(name for name in odd if name in GIT_BUSY or name in conflicts
                      or name.startswith("BISECT_") or name.endswith(".lock"))
        if busy and wait is None:
            raise Keep(f"{UNFINISHED}: {busy[0]}")
        if busy:
            _wait(self.gitdir, self.seen, now, UNFINISHED_IDLE_HOURS,
                  prefix=f"{UNFINISHED}: {busy[0]}; ")
        wanted = set(odd) | ({"index"} if busy else set())  # index keeps the raw conflict stages
        self.git_lstat, self.git_save = {}, {}
        for root, dirs, files in os.walk(self.gitdir):
            for name in dirs + files:
                full = os.path.join(root, name)
                rel = os.path.relpath(full, self.gitdir)
                st = os.lstat(full) if rel.split(os.sep)[0] in wanted else None
                if st and not (stat.S_ISDIR(st.st_mode) or stat.S_ISSOCK(st.st_mode)):
                    self.git_lstat[rel], self.git_save[rel] = st, _ask("content_id", full, st)
        self.dirty = bool(status)
        self.deleted = [path for state, path in status if "D" in state and path not in self.seen]
        self.lost = _lost_commits(self.gitdir, self.head, repo, self.git_save)
        self.twins = {}
        self.save = _files_to_save(wt, repo.primary, self.head, self.seen, self.twins)
        self.nbytes = (sum(self.seen[rel].st_size for rel in self.save)
                       + sum(st.st_size for st in self.git_lstat.values()))
        # What the removal gives back. A file with a second name elsewhere gives nothing.
        self.frees = sum(st.st_blocks * 512 for st in self.seen.values() if st.st_nlink == 1)
        # A ref, a remote's address or a pack on this machine proves nothing: an address
        # can change after a clone from a folder. Only GitHub's own answer counts.
        self.served = repo.on_github(self.head)
        if self.served is None:
            raise Keep(COMMIT_LOOKUP_FAILED)

    def still_true(self, wt: str) -> None:
        try:
            _ask("check_unchanged", wt, self.seen, own_tree=True)
        except Keep:
            raise Keep(CHANGED) from None
        if _git_files(self.gitdir) != self.git_seen:
            raise Keep(CHANGED)
        for twin, was in self.twins.items():
            try:
                now = os.lstat(twin)
            except OSError:
                raise Keep(CHANGED) from None
            if (now.st_ino, now.st_size, now.st_ctime_ns) != (was.st_ino, was.st_size, was.st_ctime_ns):
                raise Keep(CHANGED)


def _disk_of(path: str) -> int:
    return os.stat(path).st_dev


def _place(wt: str, cfg: dict, nbytes: float, make: bool = False, frees: float = 0) -> str:
    """The folder a save of nbytes goes to, or Keep. The one stop on a save is the
    fleet's disk floor. Founder, 2026-12-22: no made-up resource limits.

    `frees` is what the removal after this save gives back. A save that writes less than
    that on the same disk leaves it with more room, so the floor does not stop it:
    under the floor every tree with work stayed, 0.0 MB to write included, and the cleanup
    could not end the shortage it was for (2026-12-23). It still has to fit."""
    if not cfg.get("salvage_dir"):
        raise Keep(f"{NOWHERE}: no salvage_dir")
    dest, why = _salvage_target(cfg, wt)
    if dest is None:
        raise Keep(f"{NOWHERE}: {why}")
    disk, floor = dest, float(cfg["refuse_worktree_below_gb"])
    while not os.path.exists(disk):
        disk = os.path.dirname(disk)
    free = free_gb(disk)
    if nbytes and nbytes / 2**30 >= free:
        raise Keep(f"{NOWHERE}: {nbytes / 1e6:.1f} MB to write does not fit, {free:.2f} GB "
                   f"free at {disk}")
    gains = nbytes < frees and _disk_of(wt) == _disk_of(disk)
    if nbytes and not gains and not free - nbytes / 2**30 >= floor:
        raise Keep(f"{NOWHERE}: {nbytes / 1e6:.1f} MB to write, {free:.2f} GB free at "
                   f"{disk}, and that would pass the {floor:g} GB floor")
    if make and dest == _fallback(cfg):       # never mkdir under /Volumes (unmount)
        try:
            os.makedirs(dest, exist_ok=True)
        except OSError as exc:
            raise Keep(f"{NOWHERE}: {dest}: {exc}") from exc
        if not os.access(dest, os.W_OK | os.X_OK):
            raise Keep(f"{NOWHERE}: {dest} cannot be written")
    return dest


def _plist_paths(data: bytes) -> list[str]:
    """Every path a launchd plist names, as real paths.

    Each string is read as shell text (its tokens) and as one path, which may hold a
    space. ValueError when it is no plist, so the caller removes nothing."""
    try:
        root = plistlib.loads(data)
    except Exception as exc:
        raise ValueError(str(exc)) from exc
    home = os.path.expanduser("~")
    paths = set()
    for text in _plist_strings(root):
        text = re.sub(r"""(^|[\s"'=:])~(?=/)""", lambda m: m.group(1) + home, os.path.expandvars(text))
        found = re.findall(r"/[^\s\"'<>;:&|()]+", text)
        if text.startswith("/"):
            found.append(text)
        for path in found:
            if "\n" not in path:
                paths.add(os.path.realpath(path))
    return sorted(paths)


def _named_folders(plists: str) -> frozenset:
    if plists not in _NAMED:
        _NAMED.clear()
        _NAMED[plists] = _folder_ids(plists.splitlines())
    return _NAMED[plists]


def _ask(name: str, *args, dest: str | None = None, **kw):
    """One of disk_janitor.py's proof functions, where its refusal is a Keep. `dest` is
    the folder a save goes to."""
    dj = _janitor()
    where = types.SimpleNamespace(_salvage_target=lambda _cfg, _top: (dest, "no save folder"))
    ctx = types.SimpleNamespace(home=os.path.expanduser("~"), kept_git=[], unsaved=[],
                                salvage_store=(where, {}), log=lambda *a, **k: None)
    try:
        if name == "entries":
            return dj.entries(*args, ctx, own_tree=True)
        if name == "content_id":
            return dj.content_id(*args)
        return getattr(dj, name)(ctx, *args, **kw)
    except dj.Kept as exc:
        raise Keep(exc.reason) from exc


def _files_to_save(wt: str, primary: str | None, head: str | None, seen: dict,
                   twins: dict | None = None) -> dict:
    """{path: content id} of every file in the tree that is not a plain copy.

    The main checkout's file counts only when it is not a file of this tree: a folder
    there may link in here. It goes into twins, to be looked at again before the remove.
    A secret that neither has is never archived."""
    heads = {}
    if head is not None:
        for row in _git_bytes(wt, "ls-tree", "-r", "-z", head).split(b"\0"):
            if not row:
                continue
            meta, path = row.split(b"\t", 1)
            mode, _kind, oid = meta.split(b" ", 2)
            heads[os.fsdecode(path)] = (mode, bytes.fromhex(oid.decode("ascii")))
    dj = _janitor()
    mine = {(st.st_dev, st.st_ino) for st in seen.values()}
    save, packages = {}, None
    for rel in sorted(seen):
        st = seen[rel]
        if head is not None and rel == ".git":
            continue
        if stat.S_ISSOCK(st.st_mode):
            continue
        cid = _ask("content_id", os.path.join(wt, rel), st)
        if head is not None:
            mode = (b"120000" if stat.S_ISLNK(st.st_mode) else
                    b"100755" if st.st_mode & 0o100 else b"100644")
            if heads.get(rel) == (mode, cid):
                continue
        if dj.rebuilt(rel, seen, wt):
            continue
        if primary is not None and stat.S_ISREG(st.st_mode):
            twin = os.path.join(primary, rel)
            try:
                ts = os.lstat(twin)
                if (ts.st_mode == st.st_mode and ts.st_size == st.st_size
                        and (ts.st_dev, ts.st_ino) not in mine
                        and _ask("content_id", twin, ts) == cid):
                    twins[twin] = ts
                    continue
            except (OSError, Keep):
                pass
        if not stat.S_ISLNK(st.st_mode) and dj.is_secret(rel):
            # certifi's cacert.pem is public and in every venv; it kept finished review
            # trees for good (ASK-7562). The janitor's own check says whose file it is.
            if packages is None:
                packages = _ask("package_records", wt, seen)
            if dj.from_package(wt, rel, st, packages) is None:
                raise Keep(f"{rel} {SECRET}")
        save[rel] = cid
    return save


def _salvage_commit(wt: str, proof: Proof) -> str:
    """HEAD, or one commit that also holds what HEAD does not: its tree is the index, and
    its parents are HEAD and every commit only this tree names.

    The index is copied first, because write-tree writes to it. Name and date are fixed,
    so a run that repeats makes the same commit."""
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": "kipi-salvage",
        "GIT_AUTHOR_EMAIL": "kipi-salvage@localhost",
        "GIT_AUTHOR_DATE": "2026-12-22T00:00:00Z",
        "GIT_COMMITTER_NAME": "kipi-salvage",
        "GIT_COMMITTER_EMAIL": "kipi-salvage@localhost",
        "GIT_COMMITTER_DATE": "2026-12-22T00:00:00Z",
    })
    with tempfile.TemporaryDirectory() as folder:
        env["GIT_INDEX_FILE"] = os.path.join(folder, "index")
        shutil.copyfile(os.path.join(proof.gitdir, "index"), env["GIT_INDEX_FILE"])
        rows = _git_bytes(wt, "ls-files", "-u", "-z", env=env).split(b"\0")
        paths = sorted({row.split(b"\t", 1)[1] for row in rows if row})
        if paths:
            _git_bytes(wt, "update-index", "-z", "--force-remove", "--stdin",
                       stdin=b"\0".join(paths) + b"\0", env=env)
        tree = _git_bytes(wt, "write-tree", env=env).decode().strip()
        head_tree = _git_bytes(wt, "rev-parse", f"{proof.head}^{{tree}}").decode().strip()
        if tree == head_tree and not proof.lost:
            return proof.head
        # git's joined form. Two checks read a lone "-p" in a file that names claude as a
        # `claude -p` call (auto-commit.py met it in PR #1066, this file in PR #1505).
        args = ["commit-tree", tree, *(f"-p{sha}" for sha in (proof.head, *proof.lost)),
                "-m", f"kipi-salvage: what only {wt} held"]
        return _git_bytes(wt, *args, env=env).decode().strip()


def _bundle(wt: str, repo: Repo, cfg: dict, ref: str, commit: str, proof: Proof) -> str | None:
    """A second copy of the ref's commits on the save folder, for linear-worker.sh and for
    a repo that is lost later. The ref is the save: a commit is in the repo's own store
    before and after its tree goes. None when a remote ref here reaches every commit.

    A bundle that git cannot write or refuses keeps the tree. `bundle verify` reads its
    first lines only, so a file cut short on the disk passes: the ref still has it all."""
    if not _git_bytes(wt, "rev-list", "-n", "1", commit, "--not", "--remotes").strip():
        return None
    size = int(_git_bytes(wt, "rev-list", "--objects", "--disk-usage", commit,
                          "--not", "--remotes"))
    # The archive is written after this, so both count here: each passed alone, and the two
    # together went under the floor (PR #1505, GitHub's Codex).
    dest = _place(wt, cfg, size + proof.nbytes, make=True, frees=proof.frees)
    final = os.path.join(dest, f"{os.path.basename(repo.primary)}__"
                               f"{os.path.basename(ref)}.bundle")
    part = f"{final}.{os.getpid()}.part"
    if os.path.exists(final):        # an earlier save is never written over
        _git_bytes(wt, "bundle", "verify", "-q", final)
        return final
    try:
        _git_bytes(wt, "bundle", "create", "-q", part, ref, "--not", "--remotes")
        _git_bytes(wt, "bundle", "verify", "-q", part)
        os.replace(part, final)
    finally:
        _unlink(part)
    return final


def _save(wt: str, repo: Repo, cfg: dict, proof: Proof, by: str | None = None) -> dict | None:
    """Write what only this tree holds, and one row that names it. None when nothing is.
    `by` is set for --salvage-only, which always wants a ref. Nothing here deletes a save.

    The row is written last, so it names only copies that exist."""
    commit = _salvage_commit(wt, proof)
    want_ref = by is not None or commit != proof.head or proof.served is False
    if not want_ref and not proof.save and not proof.deleted and not proof.git_save:
        return None
    dest = _place(wt, cfg, proof.nbytes, make=True, frees=proof.frees)
    branch = _git(wt, "symbolic-ref", "--short", "-q", "HEAD")
    rec = {
        "tree": wt,
        "branch": branch.stdout.strip() if branch.returncode == 0 else "HEAD",
        "head": proof.head,
        "commit": commit,
        "ref": None,
        "bundle": None,
        "files_tar": None,
        "git_tar": None,
        "deleted": proof.deleted,
        "ts": time.strftime("%Y%m%dT%H%M%S"),
        "dir": dest,
        "target": "fallback" if dest == _fallback(cfg) else "storage",
        "removed": False,
    }
    if by is not None:
        rec["by"] = by
    if want_ref:
        name = re.sub(r"[^A-Za-z0-9_-]+", "_", os.path.basename(wt))
        tag = hashlib.sha1(wt.encode()).hexdigest()[:8]
        rec["ref"] = f"{SALVAGE_REF}{name}-{tag}-{commit}"
        _git_bytes(wt, "update-ref", rec["ref"], commit)
        rec["bundle"] = _bundle(wt, repo, cfg, rec["ref"], commit, proof)
    rec["files_tar"] = _save_files(wt, dest, proof.seen, proof.save, "tree")
    rec["git_tar"] = _save_files(proof.gitdir, dest, proof.git_lstat, proof.git_save, "gitdir")
    if not _log_salvage(rec):
        raise Keep(f"{NOWHERE}: {SALVAGE_LOG} could not be written")
    return rec


def _archived(manifest: str, wt: str, fp: str) -> str | None:
    """The archive a row already names for this folder as it is now, or None."""
    try:
        with open(manifest, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.startswith("{")]
    except (OSError, ValueError):
        return None
    return next((r["tar"] for r in rows if r.get("tree") == wt and r.get("verified")
                 and r.get("fingerprint") == fp and os.path.isfile(r.get("tar") or "")), None)


def _save_files(wt: str, dest: str, seen: dict, save: dict, prefix: str) -> str | None:
    """The archive that holds `save`, read back by bytes, or None when there is nothing
    to save. Its name comes from its content, so a run that repeats finds it there."""
    return _ask("save_proven", wt, seen, save, dest=dest, prefix=prefix) if save else None


def save_and_remove(wt: str, repo: Repo, cfg: dict, proof: Proof,
                    unlock: bool = False) -> tuple[str, str]:
    """The ONE way a tree goes: save, record, prove it unchanged, remove.
    ("removed" | "kept" | "failed", reason). git deletes file by file and reports a failure
    at the end, so after a failed remove the save can be the only copy left."""
    try:
        rec = _save(wt, repo, cfg, proof)
        # A worker claim is taken under this tree's folder lock, so the second
        # look, the census and the remove happen with the claim section closed.
        with _tree_claim_lock(wt) as claim_path:
            if _guard_held(claim_path + ".guard"):
                raise Keep(f"{CLAIM_BUSY} ({os.path.basename(claim_path)}.guard is there)")
            try:
                claim = claim_file_live(claim_path)
            except Exception as exc:
                claim = f"worker tree claim could not be read ({type(exc).__name__})"
            if claim:
                raise Keep(claim)
            live = held_dirs()
            if live is None:
                raise Keep("process census failed")
            if _in_use(wt, live):
                raise Keep("a process is working in it")
            proof.still_true(wt)     # last, so a write during the census is seen
            if unlock:
                _unlock(wt)
            done, err = remove(wt, force=proof.dirty)
    except Keep as exc:
        return "kept", str(exc)
    notes = [] if done else [err]
    if rec:
        if done:
            _log_salvage({**rec, "removed": True})
        if rec["ref"]:
            notes.append(f"salvaged to {rec['ref']}, {rec['bundle'] or 'already on a remote'}")
        if rec["files_tar"]:
            notes.append(f"{len(proof.save)} files saved to {rec['files_tar']}")
        if rec["git_tar"]:
            notes.append(f"git folder leftovers saved to {rec['git_tar']}")
    return "removed" if done else "failed", "; ".join(notes)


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
            # mtime put back must not match.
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
    """Archive a lost tree whole and record it. disk_janitor.py rule reaper-orphans deletes
    by the row, later, and only while the folder still matches its fingerprint. Its git
    folder is gone, so nothing says which commit it stood on and every file is saved."""
    manifest = os.path.expanduser(cfg.get("orphan_manifest") or "")
    if not manifest or not cfg.get("salvage_dir"):
        return why
    try:
        if _in_use(wt, held):
            raise Keep("a process is working in it")
        fp, seen = tree_fingerprint(wt), _walk(wt)
        _wait(None, seen, now, cfg.get("salvage_idle_hours", 72))
        tar = _archived(manifest, wt, fp)
        if not tar:
            save = _files_to_save(wt, None, None, seen)
            dest = _place(wt, cfg, sum(seen[rel].st_size for rel in save), make=True)
            tar = _save_files(wt, dest, seen, save, "orphan")
            if tree_fingerprint(wt) != fp:
                raise Keep(CHANGED)
            os.makedirs(os.path.dirname(manifest), exist_ok=True)
            with open(manifest, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"tree": wt, "tar": tar, "verified": True, "fingerprint": fp,
                                     "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
        return f"{why}; archived to {tar}; {JANITOR_EXIT}"
    except Keep as exc:
        return f"{why}; not archived: {exc}"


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
            r = subprocess.run(["du", "-sk", *paths], capture_output=True,
                               encoding="utf-8", errors="replace",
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
    try:
        r = _git(wt, "rev-parse", "--absolute-git-dir")
        if r.returncode == 0 and r.stdout.strip():
            h = _idle_hours(r.stdout.strip(), now)
            if h != float("inf"):
                return h
        return (now - os.path.getmtime(wt)) / 3600
    except (OSError, ValueError, subprocess.TimeoutExpired):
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
    # ASK-7562: one read for the waits. An unreadable disk does not get the
    # low-disk shortcut, and the early return in main() already ran.
    try:
        free_now = free_gb()
    except (OSError, ValueError):
        free_now = None
    try:
        short_wait = free_now is not None and free_now < float(
            cfg.get("short_wait_below_gb", 8))
    except (TypeError, ValueError):
        short_wait = False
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
    missing = {wt for wt in trees if not os.path.lexists(wt)}
    plists, bad_plists = read_plists(cfg)
    unread = sorted(set(unread))
    if not cfg.get("repo_homes"):
        print("worktree-reaper: the config names no repo_homes, so no repo was looked at")
    for path in unread:
        print(f"worktree-reaper: repo not read: {path}")
    for path in bad_plists:
        print(f"worktree-reaper: plist not read, so nothing is removed: {path}")
    rest = []
    for wt in trees:
        why = pinned_why(wt, cfg, plists)
        until = next((date for key, date in cfg.get("held_until", {}).items()
                      if os.path.realpath(os.path.expanduser(key)) == wt and
                      time.strftime("%Y-%m-%d", time.localtime(now)) < date), None)
        if why:
            pinned.append((wt, why))
        elif until:
            kept.append((wt, f"held by name until {until}"))
        elif bad_plists:       # the one not read may name a live checkout
            kept.append((wt, PLISTS_UNREAD))
        elif not PLAIN_PATH.fullmatch(wt):
            kept.append((wt, ODD_PATH))
        elif (wt not in listed and os.path.isfile(os.path.join(wt, ".git"))
              and _orphan_gitdir(wt) is None):
            kept.append((wt, f"{NOT_LISTED}; {BUILDER_BOX}" if "/T/opencode/" in wt else NOT_LISTED))
        else:
            rest.append(wt)
    trees = rest
    closed = closed_tickets(cfg, trees) if held is not None else {}
    for wt in trees:
        proof = repo = None
        if held is None:
            kept.append((wt, "process census failed"))
            continue
        try:
            ok, why = verdict(wt, repos, held, cfg, now, low_disk=short_wait)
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
            try:
                on_main, pr = _tree_state(wt, repos)
                on_main = on_main and not salvaging
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                ok, why = False, f"{why}; check failed ({exc})"
        if ok:
            # ASK-7562. ONE liveness question for every tree about to go, whatever
            # the reason: the worker claim is a gitignored file in the tree itself,
            # so a clean tree can still be held by a live run outside it.
            holds = []
            try:
                claim = claim_file_live(os.path.join(wt, ".linear-claims.json"))
            except Exception as exc:
                claim = f"worker tree claim could not be read ({type(exc).__name__})"
            if claim:
                holds.append(claim)
            try:
                lock = _lock_hold(wt, pr, closed.get(wt), cfg, now)
            except Exception as exc:
                lock = f"git worktree lock check failed ({type(exc).__name__})"
            if lock:
                holds.append(lock)
            # A lane cut and waiting its turn has no commit yet, so it looks like a finished
            # tree on main, and a lane goes on after its merge. Its mark, live or unreadable,
            # is the lane, also when the ticket is closed: the wait is only 30 minutes.
            try:
                _ids, marks = _lane_marks(wt)
            except Exception as exc:
                marks = [f"lane mark could not be read ({type(exc).__name__})"]
            holds.extend(marks)
            if holds:
                ok = False
                why = f"{why}; {'; '.join(holds)}"
        if ok:
            # THE chokepoint: nothing below runs without a Proof, and a dry run makes
            # the same one, so it names the same trees --apply would remove.
            if closed.get(wt):
                why += f"; ticket {closed[wt]} is closed"
            # ASK-7562. The proof guards the files; this wait is only for an agent
            # that is still working in the tree.
            if on_main:
                # A lane with no commit yet sits on main as well, and an agent that reads
                # or waits writes nothing. Losing the folder breaks its lane. It never
                # gets the low-disk shortcut, even when the reason also names a merged
                # PR (ASK-7562).
                wait = cfg["min_idle_hours"]
            elif pr == "OPEN":
                wait = cfg.get("open_pr_idle_hours", 2)
            elif pr == "MERGED" and not salvaging:
                wait = cfg["min_idle_hours"]
                if short_wait:
                    wait = 0
            elif pr == "CLOSED" and not salvaging:
                # A closed, unmerged PR keeps today's wait, even under a low disk.
                wait = min(cfg.get("salvage_idle_hours", cfg["min_idle_hours"]),
                           OLD_MIN_IDLE_HOURS)
            else:
                # Salvage and review-tree-remake waits are unchanged from the old
                # min_idle_hours of 6.
                wait = cfg.get("salvage_idle_hours", cfg["min_idle_hours"])
                if not salvaging or closed.get(wt):
                    wait = min(wait, OLD_MIN_IDLE_HOURS)
            if closed.get(wt) or pr == "MERGED":
                wait = min(wait, cfg.get("finished_idle_hours", wait))
            try:
                common = _common_dir(wt)
                repo = repos.setdefault(common, Repo(common))
                proof = Proof(wt, repo, now, wait)
                if proof.save or proof.git_save or proof.deleted or proof.lost or not proof.served:
                    _place(wt, cfg, proof.nbytes, frees=proof.frees)
            except Keep as exc:
                ok, why = False, f"{why}; {exc}"
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                ok, why = False, f"{why}; check failed ({type(exc).__name__}: {exc})"
        orphan = not ok and _orphan_gitdir(wt) is not None
        if orphan and (
                wt in listed or not os.path.isdir(os.path.join(_lost_repo(wt, cfg) or "", ".git"))):
            # Its commit and index are safe in the repo that moved. An archive of the files
            # alone let the janitor delete the only name they had.
            why = f"{MOVED} ({why})"
        elif orphan and apply:
            try:
                why = archive_orphan(wt, why, cfg, held, now)
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                why = f"{why}; not archived: check failed ({type(exc).__name__}: {exc})"
        stale = ok and _locked(proof.gitdir)
        if stale:
            why += "; its git worktree lock has ended"
        if not ok:
            kept.append((wt, why))
        elif not apply:
            note = (f"; {len(proof.save)} files, {proof.nbytes / 1e6:.1f} MB saved first"
                    if proof.save else "")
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
                    status, msg = save_and_remove(wt, repo, cfg, proof, unlock=stale)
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
        print(f"gone: {wt} ({MISSING if wt in missing else GONE})")
    for wt, why in pinned:
        print(f"pinned: {wt} ({why})")
    free = free_gb()
    lookup_failed = sum(1 for _, why in kept if why == LOOKUP_FAILED)
    # Two ways to do nothing that used to exit 0: GitHub answered nothing, and a tree was
    # ready to go with nowhere to put its save.
    no_answers = not removed and any(
        LOOKUP_FAILED in why or COMMIT_LOOKUP_FAILED in why for _, why in kept)
    nowhere = [wt for wt, why in kept if NOWHERE in why]
    if no_answers:
        print("worktree-reaper: GitHub lookups failed and nothing went, so this run exits 1")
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
            "blind": held is None or bool(bad_plists) or no_answers or bool(nowhere)
            or not cfg.get("repo_homes")}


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
    what a removal writes, so the re-cut loses nothing. Prints the record as JSON and
    exits 0, or "not salvaged: <why>" and exits 1.
    """
    wt = os.path.realpath(wt)
    try:
        if not os.path.isfile(os.path.join(wt, ".git")):
            raise Keep(NO_GIT_FILE)     # git would answer for the repo around it
        repo = Repo(_common_dir(wt))
        proof = Proof(wt, repo, time.time(), None)
        proof.frees = 0     # this tree stays, so its save gives nothing back
        rec = _save(wt, repo, cfg, proof, by="linear-worker.sh re-cut")
    except (Keep, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"not salvaged: {exc}")
        return 1
    print(json.dumps(rec))
    return 0


# Under the job's 30 minutes: 2 hours made "gone within an hour" impossible with free disk.
FULL_RUN_EVERY_S = 25 * 60


def _last_run_path(cfg: dict) -> str:
    return os.path.expanduser(cfg.get("last_run_stamp") or DEFAULTS["last_run_stamp"])


def _read_last_run(cfg: dict) -> float | None:
    try:
        with open(_last_run_path(cfg), encoding="ascii") as fh:
            return float(fh.read().strip())
    except (OSError, ValueError):
        return None


def _write_last_run(cfg: dict, now: float) -> None:
    """Start of a full run. A stamp that cannot be written never stops the run."""
    if "last_run_stamp" not in cfg:
        return     # not the loaded job config: no path to write
    path = _last_run_path(cfg)
    try:
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="ascii") as fh:
            fh.write(f"{now:.0f}\n")
        os.replace(tmp, path)
    except OSError as exc:
        print(f"worktree-reaper: last-run stamp not written ({exc})", file=sys.stderr)


def _may_skip_full_run(cfg: dict, now: float) -> tuple[bool, str]:
    """ASK-7562: above short_wait_below_gb, run at most every 25 minutes. A missing or
    unreadable stamp, or an unreadable free-disk figure, means run."""
    if cfg.get("_config_unread") or "last_run_stamp" not in cfg:
        # No configured stamp path: this is not the loaded job config.
        return False, ""
    try:
        free = free_gb()
        threshold = float(cfg.get("short_wait_below_gb", 8))
    except (OSError, ValueError, TypeError):
        return False, ""
    if free < threshold:
        return False, ""
    stamp = _read_last_run(cfg)
    if stamp is None:
        return False, ""
    age = now - stamp
    if age < 0 or age >= FULL_RUN_EVERY_S:
        return False, ""
    return True, (f"worktree-reaper: free={free:.1f}GB at or above {threshold:g}GB and "
                  f"the last full run started {age / 60:.0f}m ago; skipping this pass")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="remove (default: dry run)")
    ap.add_argument("--config", help="path to worktree-reaper.json")
    ap.add_argument("--salvage-only", metavar="TREE",
                    help="save one tree to a ref and a verified bundle and keep it (linear-worker.sh)")
    args = ap.parse_args(argv)
    if args.salvage_only:
        return salvage_only(args.salvage_only, load_config(args.config))
    cfg = load_config(args.config)
    if args.apply:
        skip, line = _may_skip_full_run(cfg, time.time())
        if skip:
            print(line)
            return 0
        # A dry run must not make the scheduled job skip: only a full --apply pass
        # starts the 2-hour clock.
        _write_last_run(cfg, time.time())
    refresh_deployed_copies(args.apply)
    reap_hogs(args.apply)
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
