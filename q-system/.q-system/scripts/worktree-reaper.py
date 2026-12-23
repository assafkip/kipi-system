#!/usr/bin/env python3
"""Remove finished agent worktrees, and alarm when the disk is low (ASK-2882).

THE SCAR, 2026-10-22 about 14:20 PT. The Data volume reached 0 bytes free. Every
shell, agent and launchd write failed with ENOSPC. ~/projects/_wt held 14 GB:
about 35 consulting worktrees at ~390 MB each, most for PRs merged days before.
Agents create worktrees and nothing ever removed them.

WHAT "FINISHED" MEANS. A worktree is removed only when ALL of these hold:
  - it is a linked worktree git lists for a repo under repo_homes, or a lost
    folder git no longer lists (candidates()), never a primary checkout;
  - `git status --porcelain` is empty: no modified and no untracked files, OR
    every changed path is RUN LITTER (LITTER_PATHS, ASK-7128) -- state a finished
    run wrote into the checkout instead of under ~/.config/kipi, which is the one
    case removed with --force and the one case where a change is not work;
  - it is not locked (`git worktree lock`), and for a review tree no live
    pr-review-agent.sh run holds its `<tree>.lock`;
  - no process has its working directory inside it (an agent still in it);
  - git has not touched it for `min_idle_hours`;
  - its HEAD is already on origin's default branch, OR a GitHub PR for its
    branch or HEAD is merged or closed and no PR for it is open. A review tree
    (review-trees/<owner>_<repo>__pr-<N>) is matched by the N in its name.
Anything else is kept, and the log says why. A PR lookup that FAILED keeps the
tree as "PR lookup failed" and is counted in the summary line, never read as
"no PR found" (ASK-4390).

NEVER rm. Removal is `git worktree remove` WITHOUT --force (except for salvage
below and for a litter-only tree), so git itself refuses a tree that is not
clean, and no ref is ever deleted. A branch tree's
commits stay on its branch, and still a tree goes unbundled only when its HEAD
is on a remote-tracking ref (review_worktree puts the reviewed head on
refs/remotes/pr/<N>) or GitHub itself serves that commit (refs/pull/<N>/head
keeps it after _wt_bail deletes the local ref); otherwise its commits are
bundled first, or it is kept. Files git does not track are saved too: see
"What git status does not show". A review tree is also CLAIMED through pr-review-agent.sh's own lock protocol before it is
removed (see _claim_review_tree). If the open-process census cannot be taken
(lsof fails), nothing is removed that run.

SALVAGE (ASK-6174) is the one exception to "without --force", and it is off
unless the config names `salvage_dir`. A tree kept ONLY because it is dirty, or
because it is unmerged with no PR, is salvaged when its work has been idle for
`salvage_idle_hours`, no PR for it is open, it is not locked or in use, and it
matches no `salvage_exclude` glob: its whole state is committed to
refs/kipi-salvage/<name>, bundled to `salvage_dir` on a second volume, the
bundle is verified, the tree is re-read unchanged, and only then is it removed
with --force. Anything that fails along the way keeps the tree. See salvage().
When salvage_dir fails a 15s write probe (TCC under launchd, ASK-6433) or is not
mounted, bundles go to `salvage_fallback_dir` on the internal disk, capped in
total at `salvage_fallback_max_mb`; past the cap the tree is kept. The probe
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
import tarfile
import time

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
    ("salvage waits", "idle wait ends"),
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
)
# A lock with no end: `git worktree lock` names no owner and no expiry. Measured
# 2026-12-21: 4p-case-051-session locked since 2026-11-09 "for 2026-11-10 press
# call ... Sana unlocks after", and nobody did. Past lock_stale_days, with no
# process in the tree, the lock is released and the tree goes through salvage.
JANITOR_EXIT = "disk_janitor.py rule reaper-orphans deletes it"
ORPHAN = "orphaned"
NO_EXIT = "NO EXIT"
GONE = "gone before it was read: its owner removed it during this run"


def keep_exit(why: str) -> str | None:
    """What ends this keep, or None when nothing does (the tree is reported)."""
    for marker, ends in KEEP_EXITS:
        if marker in why:
            return ends
    if re.match(r"^PR #[0-9]+ is open", why):
        return PR_CLOSER
    if why.startswith(TOUCHED):
        return "idle wait ends"
    if why == "locked":
        return "lock_stale_days ends it"
    return None
# Appended to the reason of a tree whose only changes are run litter. run() reads
# it to decide the ONE case that removes with --force: git itself refuses a dirty
# tree otherwise, and there is nothing here to save. The reason string is already
# how every verdict travels, so this carries the fact without a third return value.
LITTER_SUFFIX = "; only run litter, nothing to keep"


def load_config(path: str | None = None) -> dict:
    path = path or os.environ.get("KIPI_WORKTREE_REAPER_CONFIG") or DEFAULT_CONFIG
    cfg = dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as fh:
            cfg.update({k: v for k, v in json.load(fh).items() if not k.startswith("_")})
    except (OSError, ValueError) as exc:
        print(f"worktree-reaper: config {path} unreadable ({exc}); using defaults",
              file=sys.stderr)
    return cfg


def free_gb(path: str = "/") -> float:
    return shutil.disk_usage(path).free / 2**30


def _git(cwd: str, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True,
                          timeout=timeout)


def _note_unread(unread: list[str] | None, path: str) -> None:
    """Record and print one unread repo folder, never twice."""
    if unread is None:
        return
    real = os.path.realpath(path)
    if real in unread:
        return
    unread.append(real)
    print(f"worktree-reaper: repo not read: {real}")


def candidates(cfg: dict, unread: list[str] | None = None) -> list[str]:
    """Every linked tree git knows, plus the folders git has lost.

    ASK-7790: roots was a list of 23 names agents had used, extended five times,
    and it matched 26 of 97 trees. A name is not a fact about a tree. Git's own
    worktree list is. `unread` collects repos whose list failed, so the run can
    say the census is incomplete instead of reading it as "no trees".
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


def _pattern_pin(wt: str, cfg: dict) -> str | None:
    """The written pin that matches this real path, or None."""
    for pattern in cfg.get("pinned") or []:
        pat = os.path.realpath(os.path.expanduser(pattern))
        if fnmatch.fnmatch(wt, pat):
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


def pinned_why(wt: str, cfg: dict, plists: str) -> str | None:
    """Why this tree is pinned, or None. A longer name sharing a prefix is not.

    A plist names the tree itself or a path inside it unless the next character
    carries the name on, so new-runner-2 does not pin new-runner. Any other
    character ends the name: pinning one tree too many only keeps it.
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
    if any(re.search(re.escape(form) + r"(?![\w.-])", plists) for form in forms):
        return "a launchd plist names it"
    return None


def held_dirs() -> list[str] | None:
    """Working directories of every process. None when the census fails."""
    try:
        out = subprocess.run(["lsof", "-a", "-d", "cwd", "-Fn"], capture_output=True,
                             text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode not in (0, 1) or not out.stdout:
        return None
    return [os.path.realpath(line[1:]) for line in out.stdout.splitlines()
            if line.startswith("n/")]


def _in_use(wt: str, held: list[str]) -> bool:
    return any(h == wt or h.startswith(wt + os.sep) for h in held)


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


def _on_remote_ref(wt: str, head: str) -> bool:
    """Every commit of HEAD is on some refs/remotes/* ref, so removing a DETACHED
    tree loses none (PR #731 round 1, finding 3). A failed read keeps the tree."""
    r = _git(wt, "rev-list", "-n", "1", head, "--not", "--remotes")
    return r.returncode == 0 and not r.stdout.strip()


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
                out = subprocess.run(
                    ["gh", "pr", "list", "-R", slug, "--state", "all", "--limit", "1000",
                     "--json", "number,state,headRefName,headRefOid,createdAt"],
                    capture_output=True, text=True, timeout=120)
                if out.returncode == 0:
                    prs = json.loads(out.stdout or "[]")
                    if isinstance(prs, list):
                        self._prs = prs
                    else:
                        why = "gh output is not a list"
                else:
                    lines = (out.stderr or out.stdout).strip().splitlines()
                    why = f"gh exit {out.returncode}: {lines[0] if lines else 'no output'}"
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                why = f"{type(exc).__name__}: {exc}"
            if self._prs is None:
                print(f"worktree-reaper: {LOOKUP_FAILED} for {slug} ({why}); "
                      f"its unmerged trees are kept")
        return self._prs

    def on_github(self, sha: str) -> bool | None:
        """GitHub serves this commit (True), says it has none (False), or the
        lookup failed (None). PR #731 round 2, finding 1: _wt_bail deletes
        refs/remotes/pr/<N> and leaves the tree, so the remote-ref check alone kept
        such a tree forever while its HEAD, a PR head, sat on GitHub."""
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


def verdict(wt: str, repos: dict, held: list[str], cfg: dict, now: float) -> tuple[bool, str]:
    """(remove?, reason). Every keep names the check that kept it."""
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
    # Idle is read BEFORE status, and status runs without optional locks:
    # a plain `git status` refreshes and rewrites the index, so measuring after
    # it read every tree as touched seconds ago (dry run 2026-10-23: 50 trees).
    idle = _idle_hours(gitdir, now)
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
    # A MERGED tree goes even when it was touched recently: the work is on the
    # default branch, so the idle wait protects nothing and only holds disk.
    # Measured 2026-12-21: 19 clean trees of merged PRs held about 9 GB under the
    # 6h wait while free disk fell to 1.6 GB and dispatch stopped at its floor.
    # The wait still keeps every unmerged, closed-unmerged or no-PR tree.
    recent = idle < cfg["min_idle_hours"]
    touched = f"{TOUCHED}{idle:.1f}h ago"
    repo = repos.setdefault(common, Repo(common))
    ref = repo.default_ref()
    tail = LITTER_SUFFIX if litter else ""
    if ref and _git(wt, "merge-base", "--is-ancestor", head, ref).returncode == 0:
        if _just_cut(gitdir, cfg, now):
            return False, JUST_CUT
        return True, f"already on {ref}{tail}"
    if recent:
        merged = _tree_prs(wt, repo, head)
        if merged is None:
            return False, LOOKUP_FAILED
        if not merged or any(p.get("state") != "MERGED" for p in merged):
            return False, touched
    mine = _tree_prs(wt, repo, head)
    if mine is None:
        return False, LOOKUP_FAILED
    n = repo.review_pr(wt)
    if not mine:
        return False, NO_PR
    open_ = [p for p in mine if p.get("state") == "OPEN"]
    if open_:
        return False, f"PR #{open_[0].get('number')} is open{_open_for(open_[0], now)}"
    # Every tree, not only a review tree: a merged PR says nothing about commits
    # made in the tree after its last push.
    if not _on_remote_ref(wt, head):
        on_gh = repo.on_github(head)
        if on_gh is None:
            return False, COMMIT_LOOKUP_FAILED
        if not on_gh:
            return False, DETACHED_LOCAL if n is not None else UNPUSHED
    p = mine[0]
    return True, f"PR #{p.get('number')} {str(p.get('state')).lower()}{tail}"


def remove(wt: str, force: bool = False) -> tuple[bool, str]:
    r = _git(wt, "rev-parse", "--git-common-dir")
    primary = os.path.dirname(os.path.realpath(os.path.join(wt, r.stdout.strip())))
    # --force ONLY from salvage_and_remove, after the work is in a verified bundle
    # and the tree is re-read unchanged. Every other path stays force-free.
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
# THE SAVE. The tree's whole state (HEAD plus modified and untracked files, the
# same set `git status` sees) becomes one commit, built through a throwaway index
# so the tree and its real index are never touched. That commit is kept on
# refs/kipi-salvage/<name> in the repo and written as a git bundle to a SECOND
# volume, and `git bundle verify` must pass before anything is removed.
# Restore: `git worktree add <path> refs/kipi-salvage/<name>`, or from the bundle
# `git fetch <bundle> 'refs/kipi-salvage/*:refs/kipi-salvage/*'`.
# Ignored files are not saved, the same as the clean-tree removal above.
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
# The pre-write estimate counts loose objects and overstated a packed bundle ~11x
# (PR #992 round 3, minor), so it refuses only far over the cap. The exact cap is
# the size check after the write.
ESTIMATE_SLACK = 10


def _device(path: str) -> int:
    return os.stat(path).st_dev


def _changed_paths(wt: str) -> list[str] | None:
    """Modified and untracked (not ignored) files, relative to wt. None on a git error."""
    r = _git(wt, "ls-files", "-z", "--modified", "--others", "--exclude-standard")
    if r.returncode != 0:
        return None
    return [p for p in r.stdout.split("\0") if p]


def _work_idle_hours(wt: str, gitdir: str, now: float) -> float | None:
    """Hours since git OR any changed file was touched. An agent can edit a tree by
    absolute path from another cwd, which neither the cwd census nor git's own
    files see, so the changed files' mtimes count too."""
    paths = _changed_paths(wt)
    if paths is None:
        return None
    stamps = []
    for p in paths:
        try:
            stamps.append(os.lstat(os.path.join(wt, p)).st_mtime)
        except OSError:
            pass   # a deleted tracked file has no mtime; git's stamps still count
    file_idle = (now - max(stamps)) / 3600 if stamps else float("inf")
    return min(_idle_hours(gitdir, now), file_idle)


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
# Duplicate, with no open PR, now goes through salvage at once: a clean,
# fully pushed tree is removed with nothing to bundle, anything else is saved
# to a verified bundle first. A failed lookup is no answer and changes nothing.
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


def salvage_verdict(wt: str, why: str, repos: dict, held: list[str], cfg: dict,
                    now: float, closed: str | None = None) -> tuple[bool, str]:
    """(salvage?, reason) for a tree verdict() kept. Off unless cfg names salvage_dir.
    `closed` is the ticket id when the tree's ticket is closed: then a clean tree
    kept only by its idle clock is salvaged too, and no idle wait applies."""
    finished = closed and why.startswith(TOUCHED)
    if not cfg.get("salvage_dir") or (why not in SALVAGEABLE and not finished):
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
    idle = _work_idle_hours(wt, gitdir, now)
    # A closed ticket ends the idle wait: the work is finished by its own record,
    # and the in-use and lock checks above still keep a tree someone is in.
    wait = 0 if closed else cfg.get("salvage_idle_hours", 72)
    if idle is None or idle < wait:
        shown = "unknown" if idle is None else f"{idle:.1f}h"
        return False, f"{why}; work touched {shown} ago, salvage waits {wait}h"
    mine = _tree_prs(wt, repo, head)
    if mine is None:
        return False, LOOKUP_FAILED
    if any(p.get("state") == "OPEN" for p in mine):
        return False, f"{why}; a PR for it is open"
    dest, cannot = _preflight(wt, cfg)
    if dest is None:
        return False, f"{why}; not salvageable: {cannot}"
    if closed:
        return True, f"{why}; ticket {closed} is closed, salvage now"
    return True, f"{why}; salvage, idle {idle:.0f}h"


SNAPSHOT_TIMEOUTS = (600, 1200, 2400)


def _snapshot_attempt(wt: str, gitdir: str, head: str, timeout: int) -> tuple[str | None, str]:
    """One try: (tree id, "") or (None, git's own error line).

    SPARSE TREES (ASK-7790, 2026-12-20): the index used to be seeded with
    `read-tree HEAD`, which carries no skip-worktree bits. `git add -A` then
    refused every untracked file outside the sparse definition (exit 1, stderr
    thrown away), and all 13 trees the dry run listed stayed on disk as "could not
    snapshot". Seeding from a COPY of the tree's own index keeps the skip-worktree
    bits, so a sparse file absent on disk stays HEAD's blob and is never recorded
    as deleted; `--sparse` lets add take the work outside the definition. The
    copy is a throwaway inside gitdir, so the tree's real index never changes."""
    idx = os.path.join(gitdir, "kipi-salvage.index")
    env = dict(os.environ, GIT_INDEX_FILE=idx)
    real = os.path.join(gitdir, "index")
    # A nested repo goes into its own tar (salvage), never into this commit: git
    # add refuses one with no commit checked out, and records any other as a
    # gitlink that restores nothing (ASK-7790).
    add = ("add", "-A", "--sparse", "--", ".",
           *(f":(exclude,literal){p}" for p in _nested_repos(wt)))
    try:
        if os.path.exists(real):
            shutil.copyfile(real, idx)
            steps = [add]
        else:
            steps = [("read-tree", head), add]
        for args in steps:
            r = subprocess.run(["git", "-C", wt, *args], env=env, capture_output=True,
                               text=True, timeout=timeout)
            if r.returncode != 0:
                err = (r.stderr or r.stdout or "").strip().splitlines()
                return None, f"git {args[0]} exit {r.returncode}: {err[0][:160] if err else 'no output'}"
        out = subprocess.run(["git", "-C", wt, "write-tree"], env=env, capture_output=True,
                             text=True, timeout=timeout)
        if out.returncode != 0:
            return None, f"git write-tree exit {out.returncode}: {out.stderr.strip()[:160]}"
        return out.stdout.strip(), ""
    finally:
        try:
            os.unlink(idx)
        except OSError:
            pass


def _snapshot_why(wt: str, gitdir: str, head: str) -> tuple[str | None, str]:
    """Tree id of HEAD plus every modified and untracked file, or (None, why).

    Self-healing retry (ASK-7790): a timeout is retried with a longer timeout, at
    most 3 attempts, each logged. A git error is not retried: the same command on
    the same tree fails the same way, so the reason goes back to the caller."""
    why = ""
    for n, limit in enumerate(SNAPSHOT_TIMEOUTS, 1):
        try:
            tree, why = _snapshot_attempt(wt, gitdir, head, limit)
        except subprocess.TimeoutExpired:
            tree, why = None, f"timed out after {limit}s"
            print(f"worktree-reaper: snapshot attempt {n}/{len(SNAPSHOT_TIMEOUTS)} {wt}: "
                  f"{why}, retrying with a longer timeout" if n < len(SNAPSHOT_TIMEOUTS)
                  else f"worktree-reaper: snapshot attempt {n}/{len(SNAPSHOT_TIMEOUTS)} {wt}: {why}")
            continue
        except OSError as exc:
            tree, why = None, f"could not run git ({exc})"
        print(f"worktree-reaper: snapshot attempt {n}/{len(SNAPSHOT_TIMEOUTS)} {wt}: "
              f"{'ok' if tree else why + ' (not retried: the same input fails the same way)'}")
        return tree, why
    return None, why


def _snapshot(wt: str, gitdir: str, head: str) -> str | None:
    return _snapshot_why(wt, gitdir, head)[0]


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


def _dir_mb(path: str) -> float:
    """MB of files in path. A missing folder is 0. A folder that cannot be read
    is infinite, so the fallback cap fails closed (PR #997 round 1)."""
    total = 0
    try:
        for e in os.scandir(path):
            if e.is_file(follow_symlinks=False):
                total += e.stat(follow_symlinks=False).st_size
    except FileNotFoundError:
        return 0.0
    except OSError:
        return float("inf")
    return total / 1e6


def _fallback(cfg: dict) -> str | None:
    fb = cfg.get("salvage_fallback_dir")
    return os.path.realpath(os.path.expanduser(fb)) if fb else None


def _salvage_target(cfg: dict, wt: str) -> tuple[str | None, str]:
    """The bundle directory, or None and why: salvage_dir when it passes every
    check, else salvage_fallback_dir while its files stay under
    salvage_fallback_max_mb. The fallback is on the internal disk on purpose: a
    small bundle there frees a tree many times its size (ASK-6433)."""
    dest, why = _storage_target(cfg, wt)
    fb = _fallback(cfg)
    if dest is not None or fb is None:
        return dest, why
    if _in_protected_archive(fb):
        return None, f"{why}; salvage_fallback_dir is inside the protected archive"
    used, cap = _dir_mb(fb), cfg.get("salvage_fallback_max_mb", 500)
    if used >= cap:
        return None, f"{why}; fallback {fb} is full ({used:.0f} of {cap} MB)"
    return fb, ""


def _changed_mb(wt: str) -> float:
    total = 0
    for p in _changed_paths(wt) or []:
        try:
            total += os.lstat(os.path.join(wt, p)).st_size
        except OSError:
            pass
    return total / 1e6


def _nested_repos(wt: str) -> list[str]:
    """Changed paths that are directories: an untracked nested repo or a modified
    submodule. `git add -A` saves such a path as a bare gitlink, which restores
    nothing (PR #992 review, blocker 2), so its files go into a tar beside the
    bundle instead. ASK-7790: refusing them kept such a tree forever (ask-2557,
    a 672 KB repro fixture repo, kept since 2026-11-14)."""
    found = []
    for p in _changed_paths(wt) or []:
        full = os.path.join(wt, p.rstrip("/"))
        if p.endswith("/") or (os.path.isdir(full) and not os.path.islink(full)):
            found.append(p.rstrip("/"))
    return found


def _du_mb(paths: list[str]) -> float | None:
    """MB on disk under paths, or None when du fails (the caller keeps the tree)."""
    if not paths:
        return 0.0
    try:
        r = subprocess.run(["du", "-sk", *paths], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    kb = [int(x.split("\t")[0]) for x in r.stdout.splitlines() if x.split("\t")[0].isdigit()]
    return sum(kb) / 1024 if r.returncode == 0 and len(kb) == len(paths) else None


def _preflight(wt: str, cfg: dict) -> tuple[str | None, str]:
    """Read-only checks before any write: (bundle dir, "") or (None, why)."""
    dest, why = _salvage_target(cfg, wt)
    if dest is None:
        return None, why
    # The commit's new blobs land in the repo's object store on THIS disk first.
    # A 2 GB untracked file at 4 GB free is the 2026-10-23 ENOSPC again. A nested
    # repo's files count too: they land in its tar.
    nested = _du_mb([os.path.join(wt, p) for p in _nested_repos(wt)])
    if nested is None:
        return None, "could not measure a nested git repo's size"
    mb, cap = _changed_mb(wt) + nested, cfg.get("salvage_max_mb", 500)
    if mb > cap:
        return None, f"changed files are {mb:.0f} MB, over salvage_max_mb {cap}"
    return dest, ""


def _tar_nested(wt: str, paths: list[str], tar: str) -> str:
    """Write the nested repos to tar and prove it lists every path. "" or why."""
    try:
        made = subprocess.run(["tar", "-czf", tar, "-C", wt, *paths],
                              capture_output=True, text=True, timeout=600)
        if made.returncode != 0:
            return f"nested repo tar failed ({(made.stderr or '').strip()[:160]})"
        listed = subprocess.run(["tar", "-tzf", tar], capture_output=True, text=True,
                                timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"nested repo tar failed ({type(exc).__name__})"
    names = {n.rstrip("/") for n in listed.stdout.splitlines()}
    if listed.returncode != 0 or any(p not in names for p in paths):
        return "nested repo tar not verified"
    return ""


def _drop(wt: str, ref: str, commit: str, bundle: str | None, tar: str | None = None) -> None:
    """Undo THIS run's own half-made copy: its bundle file and the ref it just
    created (only while the ref still names that commit). The work is still in
    the tree, which is kept (PR #992 review, major 1: orphans piled up per run)."""
    for path in (bundle, tar):
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
    _git(wt, "update-ref", "-d", ref, commit)


SNAPSHOT_FAILED = "could not snapshot the tree"


def _staged_commit(wt: str, gitdir: str, head: str, stamp: str) -> tuple[str | None, str]:
    """A commit of the index when a file is staged one way and sits on disk another
    way, else None. The snapshot holds the disk version only, so the staged one
    becomes its second parent, the way `git stash` keeps it."""
    st = _git(wt, "--no-optional-locks", "status", "--porcelain")
    if st.returncode != 0:
        return None, "could not read what is staged"
    codes = [line[:2] for line in st.stdout.splitlines()]
    if any("U" in c or c in ("AA", "DD") for c in codes):
        return None, ""      # a conflict: every side of it is a commit already
    if not any(c[0] in "MTARC" and c[1] != " " for c in codes):
        return None, ""
    idx = os.path.join(gitdir, "kipi-staged.index")   # write-tree may rewrite the index it reads
    try:
        shutil.copyfile(os.path.join(gitdir, "index"), idx)
        tree = subprocess.run(["git", "-C", wt, "write-tree"], capture_output=True, text=True,
                              timeout=600, env=dict(os.environ, GIT_INDEX_FILE=idx))
    finally:
        _unlink(idx)
    made = tree if tree.returncode != 0 else _git(
        wt, "commit-tree", tree.stdout.strip(), "-p", head, "-m",
        f"kipi-salvage: what was staged in {wt} at {stamp}")
    if made.returncode != 0:
        return None, "could not save what is staged"
    return made.stdout.strip(), ""


def salvage(wt: str, cfg: dict, stamp: str) -> tuple[dict | None, str]:
    """Save the tree's work to a ref and a verified bundle. (record, "") or (None, why)."""
    bad = _not_a_tree(wt)
    if bad:
        return None, bad
    dest, why = _preflight(wt, cfg)
    if dest is None:
        return None, why
    cap = cfg.get("salvage_max_mb", 500)
    r = _git(wt, "rev-parse", "--absolute-git-dir", "--git-common-dir", "HEAD", "HEAD^{tree}",
             "--abbrev-ref", "HEAD")
    gitdir, common, head, head_tree, branch = r.stdout.splitlines()[:5]
    repo_name = os.path.basename(os.path.dirname(os.path.realpath(os.path.join(wt, common))))
    tree, snap_why = _snapshot_why(wt, gitdir, head)
    if not tree:
        return None, f"{SNAPSHOT_FAILED}: {snap_why}"
    commit = head
    staged, staged_why = _staged_commit(wt, gitdir, head, stamp)
    if staged_why:
        return None, staged_why
    if tree != head_tree or staged:
        # `-p<commit>` as one argument: call_sites.py reads a list that starts with
        # "-p" in a file naming claude as a model launch.
        c = _git(wt, "commit-tree", tree, "-p", head, *([f"-p{staged}"] if staged else []), "-m",
                 f"kipi-salvage of {wt} at {stamp} (ASK-6174)")
        if c.returncode != 0:
            return None, "commit-tree failed"
        commit = c.stdout.strip()
    # The path hash is in the name because two trees of one repo can share a
    # basename (~/.local/state/kipi/wt/ask-6038 and ~/.config/kipi/worktrees/ask-6038)
    # and be salvaged in the same second (PR #992 review, blocker 1). The empty
    # old-value makes update-ref refuse a ref that exists, so nothing is overwritten.
    tag = hashlib.sha1(wt.encode()).hexdigest()[:8]
    name = f"{os.path.basename(wt)}-{tag}-{stamp}"
    ref = SALVAGE_REF + name
    bundle = os.path.join(dest, f"{repo_name}__{name}.bundle")
    if os.path.exists(bundle):
        return None, f"{bundle} exists already"
    if _git(wt, "update-ref", ref, commit, "").returncode != 0:
        return None, f"could not write {ref} (exists already, or git refused)"
    rec = {"tree": wt, "branch": branch, "head": head, "snapshot": tree, "commit": commit,
           "ref": ref, "bundle": None, "ts": stamp, "dir": dest,
           "target": "fallback" if dest == _fallback(cfg) else "storage"}
    nested = _nested_repos(wt)
    tar = None
    if nested:
        # Restore: extract this tar into the restored tree (`tar -xzf <tar> -C <tree>`).
        tar = os.path.join(dest, f"{repo_name}__{name}.nested.tgz")
        if os.path.exists(tar):
            _drop(wt, ref, commit, None)
            return None, f"{tar} exists already"
        if dest == _fallback(cfg):
            os.makedirs(dest, exist_ok=True)
        bad = _tar_nested(wt, nested, tar)
        if bad:
            _drop(wt, ref, commit, None, tar)
            return None, bad
        # Checked here, before the already-pushed early return below: a tar on
        # the internal-disk fallback must fit its cap on every path (PR #1348
        # round 1, major).
        fcap = cfg.get("salvage_fallback_max_mb", 500)
        if dest == _fallback(cfg) and _dir_mb(dest) > fcap:
            _drop(wt, ref, commit, None, tar)
            return None, f"this nested repo tar would take fallback {dest} over {fcap} MB"
        rec["nested_tar"] = tar
    if not _git(wt, "rev-list", "-n", "1", commit, "--not", "--remotes").stdout.strip():
        return rec, ""   # every commit is on a remote already; nothing to bundle
    # Estimate first, so an over-cap history is never written to the archive
    # volume at all (PR #992 round 2, minor). A git too old for --disk-usage
    # gives no number, and the size check after the write still holds.
    # A timeout here used to escape before _drop, leaving a bundle and a ref
    # behind on every run (PR #992 round 2, major). The estimate sits inside the
    # same try for the same reason (sp-77fbccb9: its timeout left an orphan ref).
    try:
        est = _git(wt, "rev-list", "--objects", "--disk-usage", commit, "--not", "--remotes")
        # The slack is for Storage only. The fallback is the disk this job
        # protects, so there the estimate must fit the room left under its cap;
        # an overstated estimate keeps a tree, never writes 5 GB (PR #997 round 1).
        fb = dest == _fallback(cfg)
        limit = (max(0.0, cfg.get("salvage_fallback_max_mb", 500) - _dir_mb(dest)) * 1e6
                 if fb else cap * 1e6 * ESTIMATE_SLACK)
        if est.returncode == 0 and est.stdout.strip().isdigit() and int(est.stdout) > limit:
            _drop(wt, ref, commit, None, tar)
            return None, (f"unpushed history is {int(est.stdout) / 1e6:.0f} MB, over the "
                          f"{limit / 1e6:.0f} MB this {'fallback' if fb else 'salvage'} allows")
        if fb:
            os.makedirs(dest, exist_ok=True)
        made = _git(wt, "bundle", "create", bundle, ref, "--not", "--remotes", timeout=600)
        checked = made if made.returncode != 0 else _git(wt, "bundle", "verify", bundle,
                                                         timeout=600)
    except (subprocess.TimeoutExpired, OSError) as exc:   # OSError: PR #997 round 1
        _drop(wt, ref, commit, bundle, tar)
        what = "timed out" if isinstance(exc, subprocess.TimeoutExpired) else f"failed ({exc})"
        return None, f"size estimate, bundle create or verify {what}"
    if checked.returncode != 0:
        _drop(wt, ref, commit, bundle, tar)
        err = (checked.stderr or checked.stdout or "").strip().splitlines()
        return None, f"bundle not verified ({err[-1][:160] if err else 'git said nothing'})"
    # A repo with no remote refs bundles its whole history; the cap bounds what
    # lands on Storage too (PR #992 review, major 2).
    if os.path.getsize(bundle) > cap * 1e6:
        _drop(wt, ref, commit, bundle, tar)
        return None, f"bundle over salvage_max_mb {cap} (repo has little or nothing on a remote)"
    fcap = cfg.get("salvage_fallback_max_mb", 500)
    if dest == _fallback(cfg) and _dir_mb(dest) > fcap:
        _drop(wt, ref, commit, bundle, tar)
        return None, f"this bundle would take fallback {dest} over {fcap} MB"
    rec["bundle"] = bundle
    return rec, ""


def _unlock(wt: str) -> None:
    """Release a stale `git worktree lock` right before the remove. Only reached
    for a lock run() found past lock_stale_days, after the work is saved."""
    r = _git(wt, "rev-parse", "--git-common-dir")
    primary = os.path.dirname(os.path.realpath(os.path.join(wt, r.stdout.strip())))
    _git(primary, "worktree", "unlock", wt)


def salvage_and_remove(wt: str, cfg: dict, unlock: bool = False,
                       paths: list[str] | None = None) -> tuple[str, str]:
    """Save, prove nothing changed since, then remove. Any doubt keeps the tree.
    Returns ("removed" | "kept" | "failed", reason). A salvage that could not be
    made is a keep, not a failure: the work is still in the tree, untouched.
    `paths` are the files git status does not show; they go to a tar first."""
    stamp = time.strftime("%Y%m%dT%H%M%S")
    paths = paths or []
    saved = None
    if paths:
        saved, why = save_unshown(wt, paths, cfg, stamp)
        if saved is None:
            return "kept", f"not saved: {why}"
    rec, why = salvage(wt, cfg, stamp)
    if rec is None:
        _unlink(saved["tar"] if saved else None)
        # A snapshot that failed every attempt is a FAILURE, not a keep (ASK-7790):
        # as a keep it left 12 of 13 planned trees on disk with the job green.
        return ("failed" if why.startswith(SNAPSHOT_FAILED) else "kept"), f"not salvaged: {why}"
    if saved:
        rec["unshown_tar"] = saved["tar"]
    gitdir = _git(wt, "rev-parse", "--absolute-git-dir").stdout.strip()
    now_head = _git(wt, "rev-parse", "HEAD").stdout.strip()
    changed = (now_head != rec["head"] or _snapshot(wt, gitdir, now_head) != rec["snapshot"]
               or _to_save(wt, cfg, False)[0] != paths
               or (saved is not None and _stamps(wt, paths) != saved["stamps"]))
    if unlock and not changed:
        _unlock(wt)
    done, err = (False, "") if changed else remove(wt, force=True)
    rec["removed"] = done
    if rec["target"] == "fallback":   # never mkdir under /Volumes (unmount)
        try:
            os.makedirs(rec["dir"], exist_ok=True)
        except OSError:
            pass   # _log_salvage then says the log was not written
    _log_salvage(rec)
    if changed:
        return "kept", f"the tree changed during salvage (saved on {rec['ref']})"
    where = rec["bundle"] or "already on a remote"
    if saved:
        where += f"; {len(paths)} ignored files saved to {saved['tar']}"
    return ("removed", f"salvaged to {rec['ref']}, {where}") if done else ("failed", err)


# ---- What git status does not show (ASK-7790) ----
#
# MEASURED 2026-12-22 on the first full census: a planned removal,
# kipi-road-prd, held the only copy of its PRD's review findings in
# .prd-os/findings/. That folder is git-ignored, so `git status` was silent, the
# bundle did not hold it, and `git worktree remove` would have deleted it. A file
# git ignores is still a file somebody wrote. So everything git does not show is
# saved to a tar beside the bundles before the tree goes, except what is rebuilt
# (CACHE_PARTS) and what the main checkout holds byte for byte.
CACHE_PARTS = {"node_modules", ".venv", "venv", "__pycache__", ".pytest_cache",
               ".mypy_cache", ".ruff_cache", ".DS_Store"}
# A secret is never copied to an archive. One the main checkout does not hold
# keeps its tree, and the kept report shows it.
SECRET_NAMES = (".env", ".env.*", "*.pem", "*.key", "*.p12", "id_rsa*", "id_ed25519*",
                "credentials*")
SECRET_SAMPLES = (".example", ".sample", ".template")


def _is_secret(path: str) -> bool:
    name = os.path.basename(path.rstrip("/")).lower()
    return (not name.endswith(SECRET_SAMPLES)
            and any(fnmatch.fnmatch(name, pat) for pat in SECRET_NAMES))


def _same_file(a: str, b: str) -> bool:
    """Same bytes in two regular files. Any failed read is "not the same"."""
    try:
        if (os.path.islink(a) or os.path.islink(b) or not os.path.isfile(b)
                or os.path.getsize(a) != os.path.getsize(b)):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                x, y = fa.read(1 << 20), fb.read(1 << 20)
                if x != y:
                    return False
                if not x:
                    return True
    except OSError:
        return False


def _inside(folder: str, secrets: bool) -> str:
    """Why a repo nested in a tree cannot go into a tar, or "". A linked tree's
    commits can hang on its record in another repo, which a tar of its files does
    not hold, so the inner tree has to go first by its own verdict."""
    def stop(exc: OSError) -> None:
        raise exc

    for root, dirs, files in os.walk(folder, onerror=stop):
        if ".git" in files:
            with open(os.path.join(root, ".git"), encoding="utf-8", errors="replace") as fh:
                if "/worktrees/" in fh.readline():
                    return f"{INNER_TREE}: {root}"
        dirs[:] = [d for d in dirs if d not in CACHE_PARTS]
        for name in files if secrets else ():
            if _is_secret(name):
                return f"holds a secret file no other checkout has: {os.path.join(root, name)}"
    return ""


def _unshown(wt: str, primary: str) -> tuple[list[str] | None, str]:
    """(paths git status does not show and nothing else holds, "") or (None, why
    the tree stays). A path ending in "/" is a nested repo, taken whole."""
    ignored = _git(wt, "ls-files", "-z", "--others", "--ignored", "--exclude-standard")
    # -v marks a tracked file git was told not to look at: a lower-case letter is
    # assume-unchanged, S is skip-worktree. One on disk may hold an edit.
    flagged = _git(wt, "ls-files", "-z", "-v")
    if ignored.returncode != 0 or flagged.returncode != 0:
        return None, "check failed (git could not list the files it ignores)"
    paths = [p for p in ignored.stdout.split("\0") if p]
    paths += [p[2:] for p in flagged.stdout.split("\0") if p and (p[0].islower() or p[0] == "S")]
    for p in _nested_repos(wt):   # salvage() tars these; only an inner tree stops it
        why = _inside(os.path.join(wt, p), secrets=False)
        if why:
            return None, why
    keep = []
    for p in paths:
        full = os.path.join(wt, p)
        if not os.path.lexists(full):
            continue
        if p.endswith("/"):
            why = _inside(full, secrets=True)
            if why:
                return None, why
        elif CACHE_PARTS & set(p.split("/")) or p.endswith(".pyc"):
            continue
        elif _same_file(full, os.path.join(primary, p)):
            continue
        elif _is_secret(p) and not os.path.islink(full):
            return None, f"holds a secret file no other checkout has: {p}"
        keep.append(p)
    return keep, ""


def _stamps(wt: str, paths: list[str]) -> list[tuple]:
    """Name, size, mode and mtime of every file under paths: what must not move
    between the tar and the remove."""
    out = []
    for p in paths:
        full = os.path.join(wt, p.rstrip("/"))
        names = [full]
        if os.path.isdir(full) and not os.path.islink(full):
            for root, dirs, files in os.walk(full):
                names += [os.path.join(root, n) for n in dirs + files]
        for name in sorted(names):
            st = os.lstat(name)
            out.append((name, st.st_size, st.st_mode, st.st_mtime_ns))
    return out


def _tar_files(wt: str, paths: list[str], tar: str) -> str:
    """Write paths to tar, then read every file back and compare its bytes with
    the tree's. "" or why it is no proof."""
    try:
        with tarfile.open(tar, "x:gz") as out:
            for p in paths:
                out.add(os.path.join(wt, p.rstrip("/")), arcname=p.rstrip("/"))
        seen = set()
        with tarfile.open(tar, "r:gz") as back:
            for m in back:
                seen.add(m.name)
                full = os.path.join(wt, m.name)
                if m.issym() and os.readlink(full) != m.linkname:
                    return f"{m.name} does not read back the same"
                if not m.isreg():
                    continue
                with open(full, "rb") as disk:
                    saved = back.extractfile(m)
                    while True:
                        x, y = saved.read(1 << 20), disk.read(1 << 20)
                        if x != y:
                            return f"{m.name} does not read back the same"
                        if not x:
                            break
        missing = [p for p in paths if p.rstrip("/") not in seen]
        return f"{missing[0]} is not in the tar" if missing else ""
    except FileExistsError:
        raise
    except (OSError, tarfile.TarError) as exc:
        return f"{type(exc).__name__}: {exc}"


def save_unshown(wt: str, paths: list[str], cfg: dict, stamp: str) -> tuple[dict | None, str]:
    """Save paths to a tar in the salvage folder. ({tar, stamps}, "") or (None, why)."""
    dest, why = _salvage_target(cfg, wt)
    if dest is None:
        return None, why
    fb = dest == _fallback(cfg)
    room = cfg.get("salvage_max_mb", 500)
    if fb:
        room = min(room, cfg.get("salvage_fallback_max_mb", 500) - _dir_mb(dest))
    stamps = _stamps(wt, paths)
    mb = sum(size for _n, size, mode, _t in stamps if stat.S_ISREG(mode)) / 1e6
    if mb > room:
        return None, f"files git ignores are {mb:.0f} MB, over the {room:.0f} MB left for a save"
    if fb:   # never mkdir under /Volumes (unmount)
        os.makedirs(dest, exist_ok=True)
    tag = hashlib.sha1(wt.encode()).hexdigest()[:8]
    tar = os.path.join(dest, f"unshown__{os.path.basename(wt)}-{tag}-{stamp}.tgz")
    if os.path.exists(tar):
        return None, f"{tar} exists already"
    try:
        bad = _tar_files(wt, paths, tar)
    except FileExistsError:
        # Two reapers in one second (launchd and kipi-dispatch.sh). The tar is the
        # other run's verified save, so it is not ours to unlink (PR #1505 round 1).
        return None, f"{tar} exists already"
    if bad:
        _unlink(tar)
        return None, f"tar of ignored files not verified ({bad})"
    return {"tar": tar, "stamps": stamps, "dir": dest}, ""


def _unlink(path: str | None) -> None:
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


def _log_salvage(rec: dict) -> None:
    """One row in the folder the save went to (probed, or the fallback). Opening
    salvage_dir blindly had no timeout under launchd (ASK-6433)."""
    try:
        with open(os.path.join(rec["dir"], SALVAGE_LOG), "a") as fh:
            fh.write(json.dumps(rec) + "\n")
    except OSError as exc:
        print(f"worktree-reaper: salvage log not written ({exc})", file=sys.stderr)


def _to_save(wt: str, cfg: dict, litter: bool) -> tuple[list[str] | None, str]:
    """What a removal has to save beyond the bundle. A litter-only tree's changed
    files join the tar: they are not work, and saving them costs a few KB."""
    r = _git(wt, "rev-parse", "--git-common-dir")
    if r.returncode != 0:
        return None, "check failed (git could not name the main checkout)"
    primary = os.path.dirname(os.path.realpath(os.path.join(wt, r.stdout.strip())))
    paths, why = _unshown(wt, primary)
    if paths and not cfg.get("salvage_dir"):
        return None, f"{len(paths)} ignored files have nowhere to be saved"
    if paths is not None and litter and cfg.get("salvage_dir"):
        paths += [p for p in _changed_paths(wt) or [] if os.path.lexists(os.path.join(wt, p))]
    return paths, why


def save_and_remove(wt: str, cfg: dict, paths: list[str], force: bool,
                    unlock: bool) -> tuple[str, str]:
    """Remove a tree that needs no bundle, after its unshown files are in a tar."""
    saved = None
    if paths:
        saved, why = save_unshown(wt, paths, cfg, time.strftime("%Y%m%dT%H%M%S"))
        if saved is None:
            return "kept", f"not saved: {why}"
        if _to_save(wt, cfg, force)[0] != paths or _stamps(wt, paths) != saved["stamps"]:
            _unlink(saved["tar"])
            return "kept", "the tree changed during salvage"
    head = _git(wt, "rev-parse", "HEAD").stdout.strip()
    if unlock:
        _unlock(wt)
    done, err = remove(wt, force=force)
    if not saved:
        return ("removed", "") if done else ("failed", err)
    if not done:
        _unlink(saved["tar"])
        return "failed", err
    _log_salvage({"tree": wt, "head": head, "unshown_tar": saved["tar"], "removed": True,
                  "ts": time.strftime("%Y%m%dT%H%M%S"), "dir": saved["dir"]})
    return "removed", f"{len(paths)} ignored files saved to {saved['tar']}"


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


def archive_orphan(wt: str, why: str, cfg: dict) -> str:
    manifest = os.path.expanduser(cfg.get("orphan_manifest") or "")
    if not manifest or not cfg.get("salvage_dir"):
        return why
    real = os.path.realpath(wt)
    fp = tree_fingerprint(real)
    copy_of = None
    try:
        with open(manifest, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                same_tree = rec.get("tree") == real
                # A restored copy is the same archive: same folder name and
                # the same fingerprinted content. Re-archiving it added a
                # second tar for one lost tree (ASK-7790).
                same_copy = (os.path.basename(rec.get("tree") or "") == os.path.basename(real)
                             and rec.get("fingerprint") == fp)
                if ((same_tree or same_copy) and rec.get("verified")
                        and os.path.isfile(rec.get("tar", ""))
                        and rec.get("fingerprint") == fp):
                    if not same_tree:
                        copy_of = rec["tar"]
                        continue   # a later row may already name this folder
                    return f"{why}; archived to {rec['tar']}; {JANITOR_EXIT}"
    except OSError:
        pass
    if copy_of:
        # The janitor deletes only a folder the record names, so the copy gets its
        # own row and shares the tar. Without it the log promised a delete that
        # never came (PR 1503 review).
        return _record_orphan(manifest, real, copy_of, fp, why)
    dest, cannot = _salvage_target(cfg, wt)
    if dest is None:
        return f"{why}; not archived: {cannot}"
    mb, cap = _du_mb([wt]), cfg.get("salvage_max_mb", 500)
    if mb is None or mb > cap:
        return f"{why}; not archived: {'size unknown' if mb is None else f'{mb:.0f} MB'}, over salvage_max_mb {cap}"
    name = os.path.basename(real)
    tag = hashlib.sha1(real.encode()).hexdigest()[:8]
    tar = os.path.join(dest, f"orphan__{name}-{tag}-{time.strftime('%Y%m%dT%H%M%S')}.tgz")
    if dest == _fallback(cfg):
        os.makedirs(dest, exist_ok=True)
    bad = _tar_nested(os.path.dirname(real), [name, os.path.join(name, ".git")], tar)
    fcap = cfg.get("salvage_fallback_max_mb", 500)
    if not bad and dest == _fallback(cfg) and _dir_mb(dest) > fcap:
        bad = f"the tar would take fallback {dest} over {fcap} MB"
    if not bad and tree_fingerprint(real) != fp:
        bad = "the tree changed while it was archived"
    if bad:
        try:
            os.unlink(tar)
        except OSError:
            pass
        return f"{why}; not archived: {bad}"
    return _record_orphan(manifest, real, tar, fp, why)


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
    trees = candidates(cfg, unread)
    plists, bad_plists = read_plists(cfg)
    for path in bad_plists:
        print(f"worktree-reaper: plist not read, so nothing is removed: {path}")
    if not bad_plists:
        rest = []
        for wt in trees:
            why = pinned_why(wt, cfg, plists)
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
                ok, why = salvage_verdict(wt, why, repos, held, cfg, now, closed.get(wt))
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                ok, why = False, f"{why}; salvage check failed ({exc})"
            salvaging = ok
        paths: list[str] = []
        if ok:
            try:
                got, block = _to_save(wt, cfg, why.endswith(LITTER_SUFFIX))
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                got, block = None, f"check failed ({exc})"
            if got is None:
                ok, why = False, f"{why}; {block}"
            else:
                paths = got
        if not ok and why.startswith(ORPHAN) and apply:
            why = archive_orphan(wt, why, cfg)
        stale = False
        if ok:
            gd = _git(wt, "rev-parse", "--absolute-git-dir")
            days = _stale_lock_days(gd.stdout.strip(), cfg, now) if gd.returncode == 0 else None
            if days is not None:
                stale = True
                # Before the litter suffix: run() reads why.endswith(LITTER_SUFFIX)
                # to pick --force (review #1354).
                note = f"; its git worktree lock is {days:.0f}d old, past lock_stale_days"
                base = why[:-len(LITTER_SUFFIX)] if why.endswith(LITTER_SUFFIX) else why
                why = base + note + (LITTER_SUFFIX if base != why else "")
        if not ok:
            kept.append((wt, why))
        elif not apply:
            note = f"; {len(paths)} ignored files saved first" if paths else ""
            removed.append((wt, why + note + ", dry run"))
        else:
            planned += 1
            # Census re-taken per tree, right before its remove (PR #556 review):
            # the one from the start of the pass cannot see an agent that resumed
            # a dormant, clean tree while earlier trees were being checked, and
            # `git worktree remove` does not refuse a tree a process is in.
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
                live = held_dirs()
                if live is None:   # PR #731 round 2, finding 2: say what happened
                    kept.append((wt, "process census failed"))
                    continue
                if _in_use(wt, live):
                    kept.append((wt, "a process is working in it"))
                    continue
                if salvaging:
                    try:
                        status, msg = salvage_and_remove(wt, cfg, unlock=stale, paths=paths)
                    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                        status, msg = "failed", f"salvage raised {type(exc).__name__}: {exc}"
                    {"removed": removed, "kept": kept, "failed": failed}[status].append((wt, msg))
                    continue
                # --force ONLY for a litter-only tree (ASK-7128) or from salvage
                # above. git refuses a dirty tree without it, and litter is state
                # the run should never have written into the checkout; the
                # branch and every commit on it still survive the remove.
                try:
                    status, msg = save_and_remove(wt, cfg, paths,
                                                  force=why.endswith(LITTER_SUFFIX), unlock=stale)
                except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    status, msg = "failed", f"remove raised {type(exc).__name__}: {exc}"
                if status == "removed":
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
            "blind": held is None or bool(bad_plists)}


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
    """Save one tree's work to a ref and a verified bundle, logged, and never remove it.

    linear-worker.sh calls this before it re-cuts a tree whose commits diverged from its
    PR's head (ASK-7759 wave 4: chief ASK-7576 was skipped on every tick with "the tree
    holds 2 commit(s) that exist nowhere else", and nothing took that state). The same
    salvage() the reaper trusts with a removal, so the re-cut loses nothing. Prints the
    record as JSON and exits 0, or "not salvaged: <why>" and exits 1.
    """
    rec, why = salvage(os.path.realpath(wt), cfg, time.strftime("%Y%m%dT%H%M%S"))
    if rec is None:
        print(f"not salvaged: {why}")
        return 1
    rec.update(removed=False, by="linear-worker.sh re-cut")
    try:
        if rec["target"] == "fallback":
            os.makedirs(rec["dir"], exist_ok=True)
        with open(os.path.join(rec["dir"], SALVAGE_LOG), "a") as fh:
            fh.write(json.dumps(rec) + "\n")
    except OSError as exc:
        print(f"worktree-reaper: salvage log not written ({exc})", file=sys.stderr)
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
    result = run(load_config(args.config), args.apply)
    prune_plugin_rows(args.apply)
    # ASK-7790: done well short of planned is red even with no FAILED row, so a
    # run that meant to free 13 trees and freed 1 never reads as a green job.
    planned = result.get("planned", 0)
    short = planned and len(result.get("removed", [])) * 2 < planned
    # A blind run judged nothing (no process list, or a plist it could not read).
    # planned is 0 then, so only the exit code tells it from "nothing to do".
    return 1 if (result["failed"] or short or result.get("unread")
                 or result.get("blind")) else 0


if __name__ == "__main__":
    sys.exit(main())
