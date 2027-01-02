#!/usr/bin/env python3
"""disk_janitor.py: delete regenerable junk on the Mac mini, on a schedule.

Pairs with the launchd job com.kipi.disk-janitor (every 2 hours at minute 30,
--apply). Runs under /usr/bin/python3 (3.9), so no 3.10+ syntax here.

Founder-directed 2026-09-11, after the internal disk hit 1.3 GB free of 228 GB.
Measured that day: 8,776 leaked python mkdtemp dirs in the per-user temp folder
(16.7 GB, one burst on 2026-09-10), 173 PR review checkouts under
~/.config/kipi/review-trees (5.5 GB), agent worktrees under */.claude/worktrees
(4.1 GB), updater caches and installer leftovers. None of it was founder work,
and nothing swept it. "Create a process that ensures the junk gets auto cleaned
so I don't have to do this myself all the time."

Why a Python allowlist and not a shell script of recursive deletes: the
destructive-op hook exists because an agent once "fixed" a credential mismatch
by deleting a production volume (2026-05-17). A janitor with no gates is that
shape on a timer. Every rail below is there so an unattended run cannot become
that incident:

  ALLOWLIST   only the RULES below run; every target must sit directly under the
              rule's parent, which must resolve under $HOME, the per-user temp
              base, the Claude temp root (/private/tmp/claude-<uid>) or
              /private/tmp. Anything else is refused and logged, never deleted.
  AGE GATE    per rule, measured on the NEWEST mtime inside the tree, so a tree
              still being written to is young even if its top dir is old.
  GIT GATE    a checkout with a dirty `git status` is skipped; a checkout whose
              git call errors, or writes to stderr (a subdir it could not read), is
              skipped; so is a target it cannot read at all. Unknown is never clean.
  LIVE GATE   a target that holds the cwd OR any open file of a live process is
              skipped (one system-wide lsof census per run); rules can also
              require a zero-open-files check of their own.
  SYMLINKS    never followed; a symlinked entry is skipped.
  DRY DEFAULT --dry prints the plan and deletes nothing; only --apply deletes.
  LOG         one JSON line per action in ~/.config/kipi/disk-janitor.log. What
              was only looked at (skip, would-delete) goes to
              disk-janitor-last-<kind>.log next to it, replaced by the next run
              of that kind: apply (daily), floor, released, saves or dry.
  ALERT       a delete error goes to slack-notify.sh (Sana's Linear triage,
              founder-notifications.md), once per PATH: a builder can fix it. The
              path is remembered until it is gone. Exit 1 means a delete failed and
              its alert did not go out; a delivered one is not said twice.
              Free space still under FLOOR_GB, or under HARD_FLOOR_GB, after
              --apply is a LOG line only (founder ruling 2026-12-21, ASK-7790:
              "Never open a ticket on that stop").
  ONE WRITER  --apply and --floor-check hold an flock on disk-janitor.lock; a
              second run exits 0 and logs that it waited for nobody.

ASK-4228 (2026-11-09): the Data volume hit 100% (189 MiB free), a PR review died
on ENOSPC writing its transcript, and --dry said it could free 0.00 GB: every
target it was allowed to touch was too young for its age gate. The space sat in
classes that are safe at ANY age, so these rules carry their own gate instead
of an age gate:
  updater-caches          age 0; live gate only. The app downloads again.
  review-trees-finished   age 0; gh says the PR is MERGED or CLOSED (any other
                          answer, or no answer, is a skip), no live review lock,
                          plus the git and live gates.
  claude-mcp-logs         .jsonl files over 1 day under claude-cli-nodejs/*/mcp-logs-*.
  claude-session-scratch  /private/tmp/claude-<uid>/<project>/<session>/scratchpad
                          whose session has ended. A session is a UUID or the
                          12-digit short id Claude Code now uses. It is live when
                          ~/.claude/sessions holds it under a live pid, or when
                          its UUID or short id is in a command line or open file.
                          Newest write over 6h. REPORT-ONLY until
                          "session_scratch_apply": true in disk-janitor.json.
  FLOOR TRIGGER           --floor-check (launchd com.kipi.disk-janitor-floor, every
                          5 min) runs --apply when free space is under low_disk_gb(),
                          LOW_DISK_ABOVE_STOP_GB over the fleet's stop (ASK-7790), at
                          most once per FLOOR_COOLDOWN_S, plus once on the way under the
                          stop; under HARD_FLOOR_GB on every check.

ASK-4229 (2026-11-09): a killed proof script left a 5.4 GB tmp-mkdtemp dir that the
1-day gate protected while the disk sat at 190 MiB free. Rule tmp-mkdtemp now
carries floor_min_age_days = 2h, used only when trigger == "floor" (the same idle
rule as ~/.local/bin/disk-clean-tmp). The scheduled --apply keeps 1 day; the live,
symlink and newest-mtime gates are unchanged.

ASK-7790 (2026-12-22): /private/tmp held 5.8 GB of idle folders named after
tickets and 0.8 GB of pytest runs that no rule looked at. The four scratch rules
(claude-session-scratch, systmp-ticket-scratch, systmp-pytest, scratch-released)
delete a folder only when every file in it is recoverable: its exact bytes are a
git blob a remote ref reaches, or they are written to the salvage store and read
back. The tar of a folder is the "saved" line in the log. The store is
~/.local/state/kipi/worktree-salvage with JANITOR_HOME set (tests), and
worktree-reaper.py's own salvage target otherwise.
systmp-ticket-scratch looks in /private/tmp and in the per-user temp folder
(ASK-3829). It also keeps a folder put there within the run's
age bound; systmp-pytest has no gate of its own. A remote ref is our last fetch
of it, so bytes only a branch deleted on the remote held are counted as held. A
folder with nothing to save leaves no listing. To restore, `tar -xzf <tar>` and
take the files the listing names from any fleet repo with `git cat-file -p <id>`.
Equal files are in the tar once, the others as hard links to it: after a restore, `cp -R`
the folder to part them. Extended attributes and empty folders are not kept; a git folder restored from a
tar may need `mkdir -p .git/refs`.

ASK-7790 part three (2026-12-23): scratch-released also takes a folder of an open
session that is idle for 3 hours, with no marker. Only pytest's own run folders go
without a save. A save is refused when it would not free space or would leave under
HARD_FLOOR_GB. Every floor check (5 min) also takes a marked folder, whatever the free space.
To keep a folder, put a file
.scratch-keep-until in it with one line, YYYY-MM-DD: it stays through that day.

ASK-7562 (2026-12-23): the salvage store had no exit, so saves of removed worktrees
stood forever. drop_saves groups the files a salvage.jsonl row links and drops a
group only when origin provably holds every byte, or when it is an old temp save
with no bundle and no git data. The daily run (--apply) does it. It waited for a first run
by hand until 2026-12-24, and nobody made one, so the exit never ran.

ASK-7562 (2026-12-24): 1,248 folders named tmp.XXXXXX held 3.9 GB. tmp-no-git takes
one with no git at any depth and no secret file, after 6 h in the daily run and 3 h
under low disk, only when it is empty or its top-level names fit a measured shape in
NO_GIT_SHAPES. No commit names the maker of a no-git folder, so a document, mail,
media, export or unknown name stays. tmp-mktemp-shell also keeps a no-git folder
that holds one of those file types at any depth (skip-documents), listed as
kept_documents; a folder with git is unchanged. .png and .jpg are not protected:
test pages make them by the hundred. tmp-test-repos no longer needs a name in
TEST_REPO_SHAPES: an unknown
name passes when every commit of every repo in it, author and committer, has a test
address. A file with a secret name keeps the folder, also one of an installed package.

ASK-3829 (2026-12-29): the review folders of one PR stood for four days. Their names hold
no ticket, and a test in them had left a folder shut. systmp-ticket-scratch now also takes
the names our reviews, tests and simulations make (OLD_SCRATCH_RE), and opens a shut folder
before the proof. The name only says which folders are asked about, never that one may go.

ASK-8351 (2027-01-01): opencode-chats deletes the code builder's chats after 7 days without a
change, a chat with the chats started from it, and gives their space back.

ASK-7424 (2026-12-26): --floor-check stops, every 5 minutes, the programs that a run of ours left behind, and logs
each. What it kept and why is in disk-janitor-last-leftovers.log; "leftovers_apply": false turns the stop off.
No argument of a command line is logged, because one can hold a key.

Test env overrides (all optional): JANITOR_HOME, JANITOR_TMPBASE, JANITOR_NOW
(epoch seconds), JANITOR_LOG, JANITOR_LIVE (JSON list of paths; replaces the
lsof census), JANITOR_NO_OPENFILES=1 (skip the per-rule lsof +D check),
JANITOR_NO_NOTIFY=1, JANITOR_REPO (where slack-notify.sh lives),
JANITOR_CLAUDETMP (the Claude temp root), JANITOR_GH (the gh binary),
JANITOR_FREE_GB (the free-space reading; also the free-disk check before an
OpenCode VACUUM), the OpenCode db is read under JANITOR_HOME (ASK-7844), JANITOR_PROCS (JSON list of {start, exe},
or null for an unreadable process table), JANITOR_APPS (where installed apps live), JANITOR_LEFTOVER_PIDS
(with a made-up home or JANITOR_NOW, the only pids that may be stopped). Tests: test_disk_janitor_reclaim.py.
JANITOR_NO_UV=1 skips `uv cache prune` (tests set it).
"""
import argparse
import base64
import calendar
import copy
import ctypes
import csv
import errno
import fcntl
import fnmatch
import glob
import gzip
import hashlib
import io
import json
import os
import pwd
import re
import shutil
import signal
import sqlite3
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
import zlib
from pathlib import Path
from typing import Dict, List, Optional

DAY = 86400.0
# One GB here is what worktree-reaper.free_gb() counts, because its floor is what stops
# the fleet. This file divided by 1e9, so its "5 GB" was 0.37 GB under the fleet's and
# the run on the way under the stop came after the fleet had stopped (ASK-7790).
GB = 2.0 ** 30
# TWO TIERS, EACH ONE JOB (ASK-5453). This was 20 GB and fired daily with nothing
# left to clean. The reaper already WARNS at `alarm_below_gb` (10 GB, one ticket,
# constant text). The janitor now ESCALATES, with its census of the biggest dirs,
# only at `refuse_worktree_below_gb` (5 GB), where the fleet starts refusing
# worktrees and reviews: read through worktree-disk-floor.floor_of, the same value
# that refuses. PR #1169 round 2: putting the janitor on the 10 GB alarm tier made
# both detectors file a ticket daily for one condition. FLOOR_GB is only the
# fallback when the read fails.
FLOOR_GB = 5.0
# ASK-7790: the low-disk run starts this far ABOVE the level that stops the fleet.
# It used to start at the stop itself, so on 2026-12-22 the disk went 11 -> 7 GB in 17
# minutes with 4.5 GB of junk standing and nothing ran. Read from the log of 725 apply
# runs, 2026-11-09 to 2026-12-22: over the hour between two runs (FLOOR_COOLDOWN_S)
# free space fell at most 3.4 GB in 95% of 616 pairs and 4.8 GB in 98%. So 5 GB of
# head start covers the hour in about 49 of 50; the rest are caught by the extra run
# floor_check makes on the way under the stop. More buys little: a median run frees
# 0 GB, so starting at 15 would add runs, not space.
LOW_DISK_ABOVE_STOP_GB = 5.0
# The idle bound of the low-disk run for test and build scratch. The longest writer is
# an OpenCode build, bounded at 30 minutes; what a process holds is kept at any age.
LOW_DISK_IDLE_DAYS = 6.0 / 24
# 4 of 478 scratch folders were used again after 2 hours and 2 after 3, only to read
# a result (ASK-7790). Files that matter to us are saved, so the rest can go at 3 h.
SCRATCH_IDLE_HOURS = 3.0
RELEASE_MARKER = ".scratch-released"
CENSUS_FRESH_S = 60.0       # how long the list of open files may keep a folder
# A lane writes the day it needs a folder through. A bad date keeps it too: the
# marker says a person wants it, and it never gets to guess the date.
KEEP_MARKER = ".scratch-keep-until"
# The audit archive is written once a day by the rotation, so a file of 2 days is
# finished.
AUDIT_COMPRESS_DAYS = 2
# ~/.claude/audit/rotate.sh deletes *.log at find's -mtime +90. A .log.gz is out of its
# reach, so the janitor holds the same limit (PR 1552 round 1: they would stay for good).
AUDIT_KEEP_DAYS = 90
# OpenCode rereads a printed command's output at once; a big one is only worth
# keeping for the rule's one hour, and a small one for LOW_DISK_IDLE_DAYS.
TOOL_OUTPUT_HUGE = 100 * 1024 * 1024
SECRET_NAMES = (".env", ".env.*", "*.pem", "*.key", "*.p12", "id_rsa*",
                "id_ed25519*", "credentials*")
# ASK-7562 (2026-12-24): documents, mail, media and exports a no-git temp folder
# may hold for a person. .png and .jpg are left out on purpose: test pages make
# them by the hundred.
DOCUMENT_ENDINGS = (
    ".pdf", ".doc", ".docx", ".odt", ".rtf", ".pages", ".ppt", ".pptx", ".key",
    ".xls", ".xlsx", ".numbers",
    ".eml", ".emlx", ".msg", ".mbox", ".pst",
    ".mp4", ".mov", ".m4v", ".mkv", ".webm", ".mp3", ".m4a", ".wav", ".aiff",
    ".heic",
    ".csv", ".tsv", ".zip", ".ics", ".vcf",
)
SECRET_SAMPLES = (".example", ".sample", ".template")
LISTING = ".kipi-names.tsv"
# ASK-7562 (2026-12-23): a pack under 1 MB is saved like any file. A bigger one
# is asked object by object, because a clone's pack holds what GitHub has too.
PACK_ASK_BYTES = 1 << 20
QUARANTINE_PART_RE = re.compile(r"^(?:tmp_objdir-)?incoming-[A-Za-z0-9]{6}$")
TMP_PACK_RE = re.compile(r"^tmp_pack_[A-Za-z0-9]{6}$")


def is_secret(path):
    """True for a file name that must never be copied into a salvage tar."""
    name = os.path.basename(path).lower()
    if name.endswith(SECRET_SAMPLES):
        return False
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in SECRET_NAMES)


def low_disk_gb(stop_gb):
    return stop_gb + LOW_DISK_ABOVE_STOP_GB


def _floor_script_dirs():
    """Where worktree-disk-floor.py may live. launchd runs a lone deployed copy at
    ~/.config/kipi/disk_janitor.py with no siblings (PR #1169 review, major), so the
    installer writes <copy>.src naming the scripts dir it deployed from."""
    me = os.path.abspath(__file__)
    dirs = [os.path.dirname(me)]
    try:
        with open(me + ".src", encoding="utf-8") as fh:
            src = fh.read().strip()
        if src:
            dirs.append(src)
    except OSError:
        pass
    return dirs


def _fleet_floor():
    """(worktree-disk-floor module, the reaper module it reads). Raises with every
    path tried when neither place holds a copy that loads."""
    import importlib.util
    errors = []
    for d in _floor_script_dirs():
        path = os.path.join(d, "worktree-disk-floor.py")
        if not os.path.isfile(path):
            errors.append("no " + path)
            continue
        try:
            spec = importlib.util.spec_from_file_location("worktree_disk_floor", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod, mod._reaper()
        except Exception as exc:
            errors.append("%s: %r" % (path, exc))
    raise RuntimeError("; ".join(errors))


def floor_gb():
    """The fleet's refuse floor: worktree-disk-floor.floor_of(reaper config).

    A failed read falls back to FLOOR_GB and SAYS so on stderr (the launchd log);
    a silent fallback is a floor nobody can tell apart from the configured one.
    """
    try:
        mod, reaper = _fleet_floor()
        return float(mod.floor_of(reaper.load_config(), reaper)[0])
    except Exception as exc:  # a broken read must not turn the janitor off
        sys.stderr.write("disk-janitor: floor read FAILED (%s); using fallback %g GB\n"
                         % (exc, FLOOR_GB))
        return FLOOR_GB


def memory_cause():
    """memory_cause.py's one line, found like worktree-disk-floor.py (ASK-7790):
    on 2026-12-21 the low disk was swap. Never raises."""
    import importlib.util
    for d in _floor_script_dirs():
        path = os.path.join(d, "memory_cause.py")
        if not os.path.isfile(path):
            continue
        try:
            spec = importlib.util.spec_from_file_location("memory_cause", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod.cause_line()
        except Exception:
            break
    return "swap: could not read"


def largest_dirs(home, min_gb=2.0, top=5, per_dir_s=60.0, total_s=240.0):
    """The biggest directories directly under `home`, for the exhausted alert.

    why (ASK-5453): "the rest is real data" named no next step, so each ticket it
    filed was triaged from scratch. `du -sk` (allocated blocks) per top-level dir,
    a per-dir and a total time budget (60 s: `du -sk ~/projects` measured 26 s warm,
    PR #1169 review; the census runs once a day); a dir that runs out is named TIMEOUT, never
    dropped silently. Cleanup only: nothing here moves or deletes anything.
    """
    found, unmeasured = [], []
    start = time.monotonic()
    try:
        names = sorted(os.listdir(home))
    except OSError:
        return []
    for name in names:
        path = os.path.join(home, name)
        if os.path.islink(path) or not os.path.isdir(path):
            continue
        left = total_s - (time.monotonic() - start)
        if left <= 0:
            unmeasured.append(name)
            continue
        try:
            r = subprocess.run(["du", "-sk", path], capture_output=True, text=True,
                               timeout=min(per_dir_s, left))
            kb = int(r.stdout.split()[0])
        except (subprocess.TimeoutExpired, ValueError, IndexError, OSError):
            unmeasured.append(name)
            continue
        if kb / (GB / 1024) >= min_gb:
            found.append((kb, name))
    found.sort(reverse=True)
    parts = ["~/%s %.1f GB" % (n, kb / (GB / 1024)) for kb, n in found[:top]]
    if unmeasured:
        parts.append("TIMEOUT " + ", ".join(unmeasured[:5]))
    return parts


def exhausted_message(after, floor, home, **census_kw):
    msg = ("disk-janitor: internal disk still at %.1f GB free after cleanup (floor %.0f GB); "
           "junk rules are exhausted" % (after, floor))
    parts = largest_dirs(home, **census_kw)
    return msg + ("; largest under ~: " + "; ".join(parts) if parts else
                  "; no directory under ~ is over the census size")
# ASK-4228: 2 GB is where reviews started dying on ENOSPC (189 MiB free on
# 2026-11-09).
HARD_FLOOR_GB = 2.0
FLOOR_COOLDOWN_S = 3600.0
UUID_BODY = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
UUID_RE = r"^%s$" % UUID_BODY
UUID_FIND_RE = re.compile(UUID_BODY, re.I)
SESSION_PARENT_RE = r"^(?:%s|[0-9]{12})$" % UUID_BODY
# pytest removes pytest-of-<user>/pytest-<n> itself after three more runs, so what
# such a folder holds is a test's own doing, never a person's work.
PYTEST_RUN_RE = re.compile(r"(?:^|/)pytest-of-[^/]+/pytest-[0-9]+(?=/|$)")


# Claude Code names a session folder with the first 8 bytes of sha256 of its
# UUID, big endian, mod 10^12, as 12 digits (measured 2026-12-22).
def short_session_id(sid):
    digest = hashlib.sha256(str(sid).encode("utf-8")).digest()[:8]
    return "%012d" % (int.from_bytes(digest, "big") % (10 ** 12))
# pr-review-agent.sh names a tree artifact_key(<owner>/<repo>, n): '/' -> '_'.
# A GitHub owner cannot contain '_', so the first '_' splits owner from repo.
REVIEW_TREE_RE = re.compile(r"^([A-Za-z0-9-]+)_([A-Za-z0-9._-]+)__pr-([0-9]+)$")


class Kept(Exception):
    """A proven rule keeps the folder: (count-tag, reason)."""

    def __init__(self, tag, reason):
        super().__init__(tag, reason)
        self.tag = tag
        self.reason = reason


class Rule(object):
    """One class of junk. `parents` are glob patterns with {HOME} / {TMP} /
    {CLAUDETMP} tokens. `gate(ctx, path)` returns None to pass or a
    (count-tag, reason) pair to skip. `apply_switch` names a config key that must
    be JSON true before the rule deletes; while it is not, the rule reports."""

    def __init__(self, name, parents, kind="dir", match=r".*", min_age_days=7,
                 git_gate=False, open_files_gate=False, recursive=False, note="",
                 parent_match=None, gate=None, apply_switch=None, floor_min_age_days=None, wt_child=None, unlock=False,
                 shared_probe=None, ignored_dirty=False, listed=None, floor_gate=None, proven=False, archived=None,
                 clock=None):
        self.name = name
        self.parents = parents
        self.kind = kind                    # "dir", "file" or "any"
        self.match = re.compile(match)
        self.min_age_days = float(min_age_days)
        # ASK-4229: the age a target must reach when the FLOOR trigger runs. None
        # means the same as min_age_days. A killed run's orphan is fresh exactly
        # when the disk is dying, so a 1-day gate kept it for 24 h.
        self.floor_min_age_days = None if floor_min_age_days is None else float(floor_min_age_days)
        self.git_gate = git_gate
        self.open_files_gate = open_files_gate
        self.recursive = recursive          # file rules: walk the parent
        self.note = note
        self.parent_match = re.compile(parent_match) if parent_match else None
        self.gate = gate
        self.apply_switch = apply_switch
        # ASK-4234: name of a linked worktree INSIDE the target (verify.sh's tmp.X/wt).
        # Its registration lives in the main repo's .git/worktrees, so the repo to
        # prune is read from that child, not from the target itself.
        self.wt_child = wt_child
        # ASK-4234: chmod u+rwx the target's dirs before rmtree. Only for scratch with no git
        # gate: rounds 3 and 4 of PR 841 both showed that unlocking a git-gated tree lets a
        # gate that could not read it say clean. Same class twice, so the feature is scoped out.
        # UNLOCK_NO_GIT is for the temp rules: unlock_unless_git() decides, after the gates.
        self.unlock = unlock
        # ASK-3976: shared_probe(ctx, path) True means the target's blocks are shared
        # with another file (an APFS clone), so its du bytes are not what a delete frees.
        self.shared_probe = shared_probe
        # PR 849 review, finding 3: `--untracked-files=normal` hides ignored files, so a
        # clean worktree holding a local .env or output/ read as clean and was deleted.
        # True for the worktree rules: any ignored path except Python byte-code caches
        # (IGNORED_REGENERABLE) is a keep.
        self.ignored_dirty = ignored_dirty
        # ASK-7790: `listed(ctx)` returns the only real paths this rule may consider.
        # Without it reaper-orphans walked and logged 3,137 dirs per run under
        # /private/tmp to find 7. The other gates still run on what it lists.
        self.listed = listed
        # ASK-7790: a second gate, same contract as `gate`, that only the low-disk run
        # asks: it takes younger targets, so it keeps more. The daily run is unchanged.
        self.floor_gate = floor_gate
        # ASK-7790: delete only what prove() found recoverable, through the salvage
        # store. Three review rounds each found one more thing the unsafe list forgot;
        # the default is now keep (rca-janitor-lists-what-is-unsafe-2026-12-22.md).
        self.proven = proven
        # ASK-7790: archived(ctx, path) returns the content ids an outside archive
        # already holds, so prove() need not save those bytes again.
        self.archived = archived
        # newest_mtime is defined after RULES, so consider() resolves None to it
        # at call time.
        self.clock = clock


def finished_pr_gate(ctx, path):
    """review-trees-finished: pass only when GitHub says the PR is MERGED or
    CLOSED. pr-review-agent.sh reaps its own repo's finished trees at the start of
    a run, so a repo that stops getting reviews keeps its trees forever: 3.9 GB of
    them on 2026-11-09. A wrong keep costs disk; a wrong delete costs a live review
    its tree, so every unknown is a keep."""
    m = REVIEW_TREE_RE.match(os.path.basename(path))
    if not m:
        return ("skip-pr-unknown", "name is not <owner>_<repo>__pr-<n>")
    # The review holds <tree>.lock (a PID) while it reads the tree; the census
    # misses a review that is between tool calls.
    try:
        with open(path + ".lock") as fh:
            holder = fh.read().strip()
    except OSError:
        holder = ""
    if holder.isdigit() and _pid_alive(int(holder)):
        try:            # a number given out again is no holder (ASK-7562)
            again = _fleet_floor()[1]._started_after(int(holder), path + ".lock")
        except Exception:
            again = False
        if not again:
            return ("skip-lock-held", "review lock held by live pid %s" % holder)
    slug = "%s/%s" % (m.group(1), m.group(2))
    state = ctx.pr_state(slug, m.group(3))
    if state in ("MERGED", "CLOSED"):
        return None
    return ("skip-pr-open" if state == "OPEN" else "skip-pr-unknown",
            "%s#%s state %r" % (slug, m.group(3), state or "lookup failed"))


def _unlock_tree(path, top=True):
    """A review run left .claims dirs at mode 000 (2026-11-18): du and rmtree both
    hit Permission denied, which counted as an error and raised the alert. Only
    called on a target every other gate already passed for deletion."""
    # the target itself too: a mode-000 target errored on every run (review PR 841, finding 4)
    # top=False for git-gated rules: git_state() read a mode-000 checkout as not-a-repo
    # and passed, so unlocking AFTER the gate must never be what lets dirty work be deleted
    # (review round 3, major).
    if top:
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
    for root, dirs, _files in os.walk(path, followlinks=False):
        for d in dirs:
            full = os.path.join(root, d)
            if not os.path.islink(full):
                try:
                    os.chmod(full, 0o700)
                except OSError:
                    pass


UNLOCK_NO_GIT = "no-git"
# The two scratchpad rules: open what is shut, then judge the folder from the start.
UNLOCK_FOR_PROOF = "for-proof"
# ASK-7790 follow-up: prove the folder when it holds git, delete it as before when it
# does not. Not True for the temp rules: a leaked test folder with no git is not
# work; one with git goes through the proof (ASK-4229).
PROVEN_IF_GIT = "if-git"


def unlock_unless_git(ctx, path, min_age_days, after_open=None):
    """Open the folders in `path` that rmtree could not enter. None: go ahead. A
    (count-tag, reason) pair: keep it, with every mode put back as it was.

    ASK-7790: a killed test-kipi-update-safety.sh left tmp.X/inst/projects/nested/locked
    at mode 000, and each low-disk run failed on it and paged. PR 841 rounds 3 and 4 are
    why this is not _unlock_tree: a gate cannot see into a locked folder, so "no .git"
    was only true of what it could read. So nothing is opened beside a .git, and what an
    opened folder shows is held to the same two gates, git and age, before it goes.
    after_open, when given, sees the opened tree before the age decision."""
    opened = []

    def shut(d, unlock):
        if os.path.islink(d) or os.access(d, os.R_OK | os.W_OK | os.X_OK):
            return False
        if unlock:
            try:
                mode = stat.S_IMODE(os.lstat(d).st_mode)
                os.chmod(d, 0o700)
                opened.append((d, mode))
            except OSError:
                pass        # rmtree fails on it and says so
        return True

    def scan(unlock):
        """(a folder is shut, where a .git is). os.walk lists a folder only after the
        loop body has seen it, so one opened here is walked too."""
        any_shut, git = shut(path, unlock), None
        for root, dirs, files in os.walk(path, followlinks=False):
            if is_git_here(dirs, files):
                git = git or os.path.relpath(root, path)
                if unlock:
                    break
            for d in dirs:
                any_shut = shut(os.path.join(root, d), unlock) or any_shut
        return any_shut, git

    any_shut, git = scan(False)
    if not any_shut:
        return None
    if git is not None:
        return ("skip-git", "holds a .git at %s and a folder that cannot be opened" % git)
    if ctx.mode != "apply":
        return None         # a plan changes no mode
    _, git = scan(True)
    if git is not None:
        verdict = ("skip-git", "an unreadable folder in it holds a .git at %s" % git)
    else:
        verdict = after_open(path) if after_open is not None else None
        if verdict is None:
            if (ctx.now - newest_mtime(path)) / DAY < min_age_days:
                verdict = ("skip-young", "an unreadable folder in it holds a newer file")
            else:
                return None     # rmtree needs what was opened left open
    for d, mode in reversed(opened):
        os.chmod(d, mode)
    return verdict


def no_git_documents_gate(path):
    """Why a no-git folder holds a person's document, mail, media or export, or None.

    The file may be at any depth. A .git anywhere leaves the decision to the
    existing git path. A folder that cannot be read keeps it, as elsewhere.
    """
    found = None
    unreadable = []
    for root, dirs, files in os.walk(path, followlinks=False, onerror=unreadable.append):
        dirs.sort()
        if is_git_here(dirs, files):
            return None
        for name in sorted(files):
            if found is None and name.lower().endswith(DOCUMENT_ENDINGS):
                found = os.path.join(root, name)
    if found is not None:
        return ("skip-documents", "holds %s" % found)
    if unreadable:
        return ("skip-unreadable", "cannot read all of it: %s" % unreadable[0])
    return None


def mktemp_shell_gate(ctx, path):
    """tmp-mktemp-shell: pass a plain mktemp dir, keep any git checkout in it that git
    cannot vouch for. ASK-5443: this rule had no git gate, so the parked worktrees
    tmp-verify-staged keeps (skip-not-snapshot) fell through to it at day 7 and were
    rmtree'd with their uncommitted work. Checked: the target itself and each
    top-level child (wt/ is the shape agents use) whose .git lexists. ASK-7562
    (2026-12-24): without git, a document, mail, media or export at any depth keeps
    the folder as skip-documents; for a folder with git nothing changes."""
    candidates = [path]
    try:
        names = sorted(os.listdir(path))
    except OSError:
        return ("skip-unreadable", "target is not readable; cannot look for a checkout")
    candidates += [os.path.join(path, n) for n in names
                   if not os.path.islink(os.path.join(path, n)) and os.path.isdir(os.path.join(path, n))]
    saw_git = False
    for c in candidates:
        if not os.path.lexists(os.path.join(c, ".git")):
            continue
        saw_git = True
        # ignored=True: an agent's .env or build output is work too; only byte-code
        # caches are exempt (git_state's IGNORED_REGENERABLE).
        state = git_state(c, ignored=True)
        if state != "clean":
            return ("skip-git-" + state, "%s is a git checkout git reports %s" % (c, state))
        # A clean detached HEAD on no ref may be the only copy of a commit; the
        # worktree's reflog goes with the delete.
        head = _git_out(c, "symbolic-ref", "-q", "HEAD")
        if head[1] == 0:
            # On a branch. In a linked worktree (.git is a file) the branch lives in the
            # main repo, so the delete loses nothing. A standalone clone (.git is a dir)
            # holds its branches itself: keep it unless every local branch is pushed.
            if os.path.isdir(os.path.join(c, ".git")):
                ahead = _git_out(c, "for-each-ref", "refs/heads", "--format=%(refname:short) %(upstream:short) %(upstream:track)")
                if ahead[1] != 0:
                    return ("skip-git-error", "%s: git could not list branches" % c)
                # Ref names cannot hold a space, so split is exact. No upstream leaves
                # one field. git 2.54 prints track as "[ahead 1]", "[ahead 1, behind 2]"
                # or "[gone]" (probed 2026-11-18). Read the track field only: matching
                # the whole line kept a synced branch named "ahead-x" (PR 853 review).
                for line in ahead[0].splitlines():
                    parts = line.split(None, 2)
                    track = parts[2] if len(parts) > 2 else ""
                    if len(parts) < 2 or "ahead" in track or track == "[gone]":
                        return ("skip-unpushed", "%s: standalone clone with an unpushed branch (%s)" % (c, line.strip()))
            continue
        if head != ("", 1):
            return ("skip-git-error", "%s: git could not read HEAD" % c)
        # Not refs/bisect or refs/worktree: those live in the folder that goes.
        out = _git_out(c, "for-each-ref", "--contains", "HEAD", "--count=1", "--format=%(refname)",
                       "refs/heads", "refs/tags", "refs/remotes")
        if out[1] != 0 or not out[0].strip():
            return ("skip-unreachable", "%s HEAD is detached on no ref" % c)
    if saw_git:
        return None
    verdict = no_git_documents_gate(path)
    if verdict is not None and verdict[0] == "skip-unreadable" and ctx.mode == "apply":
        return None
    return verdict


# tmp-test-repos: what the shell tests leave in a `mktemp -d` folder, by the names at its top:
# those that must be there, and the others it may hold. One more name means it is not a test's.
TEST_REPO_SHAPES = (
    # test-kipi-update-*.sh, test-apply-claude-changes.sh
    (("inst", "skel"), r"out[0-9]*|outside|hook-ran|bin|gh\.(?:log|pr)|origin\.git|fork\.git|other|orphan"),
    (("inst-a", "inst-b", "skel"), r"out[0-9]*"),
    (("instance", "skeleton"), r"bin"),
    (("host", "skel", "wt"), r"out[0-9]*"),
    (("a", "b", "skel"), r"out[0-9]*"),
    # test-dispatch-pinned.sh
    (("log", "main", "pinned"), r"upstream|t|paged\.txt|pinned-paged-create-failed|dispatch-[a-z.-]+"
                                r"|notify(?:-broken)?\.sh|(?:cap5|silent|no-readvance|(?:one-pass-|forcing-)?wrapper"
                                r"(?:-nopage|-r2)?)\.sh"),
    (("origin.git", "repo"), r"$^"),
)


def is_test_repo_shape(names):
    names = set(names)
    return any(names >= set(must) and all(re.fullmatch(may, n) for n in names - set(must))
               for must, may in TEST_REPO_SHAPES)


# ASK-7562 (2026-12-24): no commit speaks for a folder without git, so tmp-no-git
# takes only the layouts measured that day, or an empty folder. The list is on
# purpose: a document, mail, media, export or an unknown name stays.
NO_GIT_SHAPES = (
    # Made-up slide decks: 10 folders, 66 to 69 MB each, copies of a repo's decks folder.
    (("base", "mine", "check.py", "make.py", "made-up.pdf", "base.txt", "mine.txt"),
     r"build\.py|chrome|lesson\.pptx|none|note\.md|office|page\.html|p2\.html|words"),
    # The video checker's 137 MB fixture. Each optional output may have .main/.mine.
    (("main", "mine", "frames", "good", "poster", "poster.main", "poster.mine",
      "no-sound", "no-sound.main", "no-sound.mine"),
     r"(?:dash|no-label|no-source|nothing|scene-gap|too-loud|too-quiet)(?:\.main|\.mine)?"
     r"|home|page|rest"),
)


def is_no_git_shape(names):
    names = set(names)
    return any(names >= set(must) and all(re.fullmatch(may, n) for n in names - set(must))
               for must, may in NO_GIT_SHAPES)


# ASK-7562: every made-up address our test scripts commit with, exactly, and no rule for a
# domain. The first version took all of .invalid and .test, and this Mac's GLOBAL git
# identity is ci@kipi.invalid: any scratch repo with real, unpushed work read as a test
# (second reader of PR 1745; 117 of 929 folders held such commits). t@t.co and *.local
# are real identities here too. A test address missing here only keeps a folder.
TEST_ADDRESSES = frozenset((
    "a@b", "containment@example.invalid", "dev@acme-corp.com", "fixture@example.test",
    "guard@test", "sweep@test.local", "t@e", "t@e.com", "t@example.com",
    "t@example.invalid", "t@example.test", "t@t", "t@t.invalid", "t@t.local",
    "t@t.t", "t@t.test", "test@example.com", "test@example.invalid",
))

def is_test_address(address):
    """ASK-7562 (2026-12-24): the made-up addresses the shell tests commit with.

    A list of folder names never catches up; the commits themselves do.
    """
    return address.strip().lower() in TEST_ADDRESSES


def _real_first_commits(ctx):
    """The first commits of our real repos, read once per run. None: one could not be read,
    so nothing can be shown to be no copy of a real repo."""
    if not hasattr(ctx, "real_first_commits"):
        import glob
        repos = set(_fleet_repos(ctx))
        # _worktrees/, _archive/ and repos beside a project's own (consulting/x).
        repos.update(r for r in glob.glob(os.path.join(ctx.home, "projects", "*", "*"))
                     if os.path.isdir(os.path.join(r, ".git")))
        found = set()
        for repo in sorted(repos):
            out = _git_out(repo, "rev-list", "--max-parents=0", "--all")
            if out[1] != 0:
                found = None
                break
            found.update(out[0].split())
        ctx.real_first_commits = found
    return ctx.real_first_commits


def _outside(top, repo, url):
    """Is this remote anything but a path inside `top`? repo: what a relative path starts from."""
    if url.startswith("file://"):
        url = url[len("file://"):]
    elif "://" in url or ":" in url.split("/", 1)[0]:
        return True         # a URL, or host:path
    return not _is_inside(top, os.path.join(repo, url))


def _is_inside(top, path):
    return os.path.realpath(path).startswith(os.path.realpath(top) + os.sep)


def newest_written(ctx, path):
    """newest_mtime without the two dates that a plain `git status` changes: the index and
    the git folder that holds it. On 2026-12-24 this janitor's own looks had made 1,692
    finished test folders (1.6 GB) young again. A commit, a fetch or an add writes more
    than those two, so it still counts."""
    newest = 0.0
    for root, dirs, files in os.walk(path, followlinks=False):
        looked_at = {"index"} if "HEAD" in files and "index" in files else set()
        for full in [os.path.join(root, f) for f in files if f not in looked_at] + ([] if looked_at else [root]):
            try:
                newest = max(newest, os.lstat(full).st_mtime)
            except OSError:
                return ctx.now      # cannot tell its age: young
    return newest


def newest_written_or_ctime(ctx, path):
    """The later of the last write inside and the folder's own ctime.

    A rename keeps the files' mtimes but moves the folder's ctime; a copy made
    with old times has a new one. ctime cannot be set, so it is the honest
    "put here" clock. An unreadable one reads as now: young, and kept.
    """
    newest = newest_written(ctx, path)
    try:
        return max(newest, os.lstat(path).st_ctime)
    except OSError:
        return ctx.now


def codex_marketplace_work_gate(ctx, path):
    """An update work folder belongs to the one parent its name was measured in.

    ASK-7562 (2026-12-24): upgrades live in marketplaces/.staging and backups
    beside the live marketplaces. A matching name in the other parent is not one
    of the measured work folders, so it stays.
    """
    name = os.path.basename(path)
    parent = os.path.basename(os.path.dirname(path))
    pairs = (("marketplace-upgrade-", ".staging"),
             ("marketplace-backup-", "marketplaces"))
    if any(name.startswith(prefix) and parent == folder for prefix, folder in pairs):
        return None
    return ("skip-other-parent", "%s is not an update work folder in %s" % (name, parent))


def test_repos_gate(ctx, path):
    """tmp-test-repos: pass a folder whose repos are all made up.

    WHY (ASK-7444, ASK-7562). On 2026-12-24 1,989 idle folders of shell tests held git, and the rules
    beside this one keep each repo they cannot prove to be pushed. These never will be. The
    coordinator's proof, both halves: every remote is a path inside the same folder, or there is
    none, and no first commit in it is the first commit of a real repo of ours, so it is no clone
    with work in it. What cannot be read keeps the folder. The age and the live census ran before.

    ASK-7562 (2026-12-24): the names alone kept 596 folders (1.64 GB) whose names
    were not in TEST_REPO_SHAPES. A known shape still passes on its names. Any
    other name passes on the facts: every commit of every repo, author and
    committer, has a test address. A repo with no commit passes this check only
    when it has no remote. All the other checks still run for every folder.
    """
    def shut(err):
        raise err

    places = []
    try:
        known_shape = is_test_repo_shape(os.listdir(path))
        for root, dirs, files in os.walk(path, followlinks=False, onerror=shut):
            for name in files:
                full = os.path.join(root, name)
                if is_secret(full):
                    return ("skip-secret", "holds %s" % full)
            for name in (n for n in dirs + files if n.lower() == ".git"):
                places.append((root, os.path.join(root, name)))
            if "HEAD" in files and "objects" in dirs and "refs" in dirs:
                if os.path.basename(root).lower() != ".git":
                    places.append((root, root))
        if not places:
            if known_shape:
                return ("skip-no-git", "holds no git; tmp-no-git decides it")
            return ("skip-other-shape", "its names are not those of a known shell test")
        real = _real_first_commits(ctx)
        if real is None:
            return ("skip-git-error", "the first commits of our own repos could not be read")
        for repo, gitdir in places:
            if os.path.isfile(gitdir):      # a linked worktree or a submodule
                with open(gitdir, encoding="utf-8") as fh:
                    gitdir = os.path.join(repo, fh.read().split("gitdir:", 1)[1].strip())
            if os.path.islink(gitdir) or not _is_inside(path, gitdir):
                return ("skip-git-outside", "%s belongs to a repo outside this folder" % repo)
            linked = os.path.join(gitdir, "worktrees")
            for name in os.listdir(linked) if os.path.isdir(linked) else []:
                with open(os.path.join(linked, name, "gitdir"), encoding="utf-8") as fh:
                    tree = fh.read().strip()
                if os.path.lexists(tree) and not _is_inside(path, tree):
                    return ("skip-git-outside", "%s has a worktree outside this folder: %s" % (repo, tree))
            # The folder is named, so git never answers from a repo further up.
            git = "--git-dir=" + gitdir
            urls = _git_out(repo, git, "config", "--get-regexp", r"^remote\..*\.(push)?url$")
            if urls[1] not in (0, 1):       # 1: there is none
                return ("skip-git-error", "%s: git could not read the remotes" % repo)
            for line in urls[0].splitlines():
                if _outside(path, repo, line.split(" ", 1)[-1]):
                    return ("skip-remote", "%s has a remote outside this folder" % repo)
            first = _git_out(repo, git, "rev-list", "--max-parents=0", "--all", "--reflog")
            if first[1] != 0:
                return ("skip-git-error", "%s: git could not read the first commits" % repo)
            if real & set(first[0].split()):
                return ("skip-real-repo", "%s starts from the first commit of a real repo of ours" % repo)
            if not known_shape:
                has_remote = bool(urls[0].strip())
                commits = _git_out(repo, git, "log", "--all", "--reflog", "--format=%ae%x09%ce")
                if commits[1] != 0:
                    return ("skip-git-error", "%s: git could not read the commits" % repo)
                rows = commits[0].splitlines()
                if not rows:
                    if has_remote:
                        return ("skip-other-shape", "%s has no commit but a remote" % repo)
                    continue
                for row in rows:
                    addresses = row.split("\t")
                    if len(addresses) != 2 or not all(is_test_address(a) for a in addresses):
                        return ("skip-other-shape", "%s has a commit by %s"
                                % (repo, row.replace("\t", " / ")))
    except (OSError, ValueError, IndexError) as err:
        return ("skip-unreadable", "cannot read all of it: %s" % err)
    return None


def _git_out(path, *args):
    """(stdout, returncode) of `git -C path args`; -1 when git cannot run, -2 on any
    stderr (git did not see everything)."""
    try:
        r = subprocess.run(["git", "-C", path] + list(args), capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return ("", -1)
    if r.stderr.strip():
        return (r.stdout, -2)
    return (r.stdout, r.returncode)


def session_ended_gate(ctx, path):
    """claude-session-scratch: pass only when the session is provably over.

    An idle interactive session holds no file and carries no uuid in its command
    line (measured 2026-11-09 on 6 live sessions), so the registry Claude Code
    keeps in ~/.claude/sessions/<pid>.json is the signal that sees it. A folder
    named with 12 digits is live when it is the short id of a registered UUID,
    or of a UUID in a command line or open file. Anything this cannot read is
    'unknown', and unknown keeps the folder. Once it is over, what may be lost
    is decided by the proof.
    """
    sid = os.path.basename(os.path.dirname(path))
    live = ctx.session_liveness()
    if live is None:
        return ("skip-session-unknown", "session liveness unknown: %s" % ctx.session_err)
    ids, haystack = live
    if sid in ids:
        return ("skip-session-live", "session %s is registered to a live pid" % sid)
    shorts = getattr(ctx, "_short_live_ids", None)
    if shorts is None:
        shorts = set(short_session_id(x) for x in ids)
        shorts.update(short_session_id(x) for x in UUID_FIND_RE.findall(haystack))
        ctx._short_live_ids = shorts
    if sid in shorts:
        return ("skip-session-live", "session %s is the short id of a live session" % sid)
    if sid in haystack:
        return ("skip-session-live", "session %s is in a running process or open file" % sid)
    reason = keep_marker(ctx, path)
    if reason is None:
        try:
            children = sorted(os.listdir(path))
        except OSError:
            children = []
        for name in children:
            child = os.path.join(path, name)
            if os.path.islink(child) or not os.path.isdir(child):
                continue
            reason = keep_marker(ctx, child)
            if reason is not None:
                break
    if reason is not None:
        return ("skip-kept-until", reason)
    return None


CLONE_WINDOW_S = 10.0


def _app_bundle_id(app, cache):
    """CFBundleIdentifier of an .app, or None. Cached per run."""
    if app not in cache:
        import plistlib
        try:
            with open(os.path.join(app, "Contents", "Info.plist"), "rb") as fh:
                cache[app] = plistlib.load(fh).get("CFBundleIdentifier")
        except Exception:
            cache[app] = None
    return cache[app]


MAIN_EXE_RE = re.compile(r"^(/.+?\.app)/Contents/MacOS/[^/]+$")


def clone_live_gate(ctx, path):
    """chrome-code-sign-clone (ASK-3976). Pass only an orphan clone. Keep when:
    the process table cannot be read; this clone was born within CLONE_WINDOW_S
    of a running main process of its bundle (measured: clone LowSzi born
    11:10:54, its Chrome started 11:10:53); or some running main process of the
    bundle has no clone born near its start, because then which clone it uses
    cannot be told and every one is kept."""
    procs = ctx.processes()
    if procs is None:
        return ("skip-procs-unknown", "process table could not be read")
    parent = os.path.dirname(path)
    bundle = os.path.basename(parent)[:-len(".code_sign_clone")]
    # PR 849 review, finding 1 (major): this gate failed OPEN. A running Chrome
    # whose Info.plist could not be read, or whose bundle id differed from the
    # folder name, was not counted, `starts` came out empty and every clone was
    # deleted, the live one included. So the app is read from the clone itself,
    # and an unreadable plist, or a running process of that app that does not
    # resolve to this bundle id, keeps everything.
    try:
        apps = [n[:-len(".bundle")] for n in os.listdir(path) if n.endswith(".app.bundle")]
    except OSError:
        return ("skip-procs-unknown", "cannot list this clone to tell which app it is")
    if not apps:
        return ("skip-procs-unknown", "clone holds no <App>.app.bundle; its app cannot be told")
    needles = ["/%s/Contents/MacOS/" % a for a in apps]
    bare = set(a[:-len(".app")] for a in apps)
    starts = []
    for start, exe in procs:
        m = MAIN_EXE_RE.match(exe)
        # Helpers live under Contents/Frameworks/.../Helpers/X.app; only the
        # outermost .app is a main process.
        if m and "/Contents/" not in m.group(1):
            bid = _app_bundle_id(m.group(1), ctx.bundle_cache)
            if bid is None:
                return ("skip-procs-unknown", "cannot read the bundle id of running %s" % m.group(1))
            if bid == bundle:
                starts.append(start)
                continue
        if any(n in exe for n in needles) or exe.strip() in bare:
            return ("skip-procs-unknown", "running %r did not resolve to bundle %s" % (exe, bundle))
    if not starts:
        return None
    births = []
    try:
        siblings = os.listdir(parent)
    except OSError as e:
        # finding 6: unguarded, this aborted the whole run.
        return ("skip-procs-unknown", "cannot list the clone folder (%s)" % e)
    for name in siblings:
        try:
            births.append(os.stat(os.path.join(parent, name)).st_birthtime)
        except (OSError, AttributeError):
            return ("skip-procs-unknown", "cannot read a sibling clone's birth time")
    try:
        mine = os.stat(path).st_birthtime
    except (OSError, AttributeError):
        return ("skip-procs-unknown", "cannot read this clone's birth time")
    for st in starts:
        if abs(mine - st) <= CLONE_WINDOW_S:
            return ("skip-live-clone", "born %.0fs from a running %s start" % (mine - st, bundle))
    for st in starts:
        if not any(abs(b - st) <= CLONE_WINDOW_S for b in births):
            return ("skip-live-unmatched", "a running %s has no clone born at its start" % bundle)
    return None


F_LOG2PHYS_EXT = 65     # <sys/fcntl.h>; struct log2phys is #pragma pack(4): uint32, off_t, off_t


def _phys_offset(path):
    import fcntl as _f
    import struct
    fd = os.open(path, os.O_RDONLY)
    try:
        out = _f.fcntl(fd, F_LOG2PHYS_EXT, struct.pack("=Iqq", 0, 1 << 20, 0))
        return struct.unpack("=Iqq", out)[2]
    finally:
        os.close(fd)


def clone_shares_app_blocks(ctx, path):
    """True when the clone's biggest file sits on the same physical blocks as the
    installed app's copy, so deleting the clone frees about nothing. Measured
    2026-11-18: the 531 MB framework had one physical address in all 5 clones and
    in /Applications. An orphan owns its blocks only after an app update; then
    the paths or the extents differ and this returns False. Any doubt is False,
    which reports du bytes as before."""
    try:
        bundles = [n for n in os.listdir(path) if n.endswith(".app.bundle")]
    except OSError:
        return False
    if len(bundles) != 1:
        return False
    clone_app = os.path.join(path, bundles[0])
    src_app = os.path.join(ctx.apps_dir, bundles[0][:-len(".bundle")])
    best, best_size = None, 0
    for root, _dirs, files in os.walk(clone_app, followlinks=False):
        for n in files:
            full = os.path.join(root, n)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            # nlink > 1 is the hardlinked main binary: same inode, proves nothing.
            if st.st_nlink == 1 and st.st_size > best_size and not os.path.islink(full):
                best, best_size = full, st.st_size
    if best is None:
        return False
    src = os.path.join(src_app, os.path.relpath(best, clone_app))
    try:
        if os.path.getsize(src) != best_size:
            return False
        return _phys_offset(best) == _phys_offset(src)
    except (OSError, IOError):
        return False


ORPHAN_MANIFEST = "worktree-orphans.jsonl"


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


def orphan_manifest_trees(ctx):
    """Real paths the reaper recorded as archived orphans. Read once per run."""
    if getattr(ctx, "_orphan_trees", None) is None:
        found = set()
        try:
            with open(os.path.join(_kipi_dir(ctx.home), ORPHAN_MANIFEST), encoding="utf-8") as fh:
                for raw in fh:
                    try:
                        rec = json.loads(raw)
                    except ValueError:
                        continue
                    if (isinstance(rec, dict) and isinstance(rec.get("tree"), str)
                            and rec.get("tree")):
                        found.add(rec["tree"])
        except OSError:
            pass
        ctx._orphan_trees = found
    return ctx._orphan_trees


def _orphan_archive_records(ctx, tree):
    """Verified manifest rows for one real tree whose recorded tar is named."""
    real = os.path.realpath(tree)
    found = []
    try:
        with open(os.path.join(_kipi_dir(ctx.home), ORPHAN_MANIFEST), encoding="utf-8") as fh:
            for raw in fh:
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(rec, dict) or rec.get("tree") != real:
                    continue
                if rec.get("verified") is not True:
                    continue
                tar = rec.get("tar")
                if isinstance(tar, str) and tar:
                    found.append(rec)
    except OSError:
        pass
    return found


def _archive_ids(ctx, tree, tar):
    """Content ids of one recorded tar's members, read once per path and mtime."""
    cache = getattr(ctx, "_archived_tar_ids", None)
    if cache is None:
        cache = {}
        ctx._archived_tar_ids = cache
    try:
        key = (os.path.realpath(tar), os.stat(tar).st_mtime_ns)
    except OSError:
        key = (os.path.realpath(tar), None)
    if key in cache:
        return cache[key]
    ids = set()
    try:
        ids = set(cid for cid in _tar_readback(tar).values() if cid is not None)
    except Exception as e:
        log = getattr(ctx, "log", None)
        if log is not None:
            log("reaper-orphans", tree, "note",
                reason=("cannot read recorded archive %s: %s" % (tar, e))[:500])
    cache[key] = ids
    return ids


def _fresh_archive_ids(ctx, tree):
    """Content ids of every recorded tar, read from disk with no cache."""
    ids = set()
    for rec in _orphan_archive_records(ctx, tree):
        try:
            ids.update(cid for cid in _tar_readback(rec["tar"]).values()
                       if cid is not None)
        except Exception:
            continue
    return ids


def orphan_archived_ids(ctx, path):
    """Content ids held by every recorded, verified tar of this tree."""
    ids = set()
    for rec in _orphan_archive_records(ctx, path):
        ids.update(_archive_ids(ctx, path, rec["tar"]))
    return ids


def _reaper_pin_verdict(real):
    """Why the reaper's pins keep this real tree, or None."""
    try:
        _mod, reaper = _fleet_floor()
    except Exception as e:
        return ("skip-pinned", "pins could not be read: %s" % e)
    if not hasattr(reaper, "pinned_why"):
        # A reaper without pinned_why has no pins to read, so the check passes.
        return None
    try:
        cfg = reaper.load_config()
        text, bad = reaper.read_plists(cfg)
        if bad:
            return ("skip-pinned", "launchd plists could not be read: %s" % (bad,))
        why = reaper.pinned_why(real, cfg, text)
    except Exception as e:
        return ("skip-pinned", "pins could not be read: %s" % e)
    if why is not None:
        return ("skip-pinned", why)
    return None


def orphan_archived_gate(ctx, path):
    """ASK-7790. Pass only a tree git has lost (its .git file names a git dir that
    is gone) whose folder worktree-reaper.py has archived to a tar it listed back,
    recorded in ~/.config/kipi/worktree-orphans.jsonl. Founder, 2026-12-21: "I
    don't think any work tree anywhere should be untouched forever." Measured that
    day: 7 such trees, kept by every rule because git could not read them."""
    held = kept_until(ctx, path)
    if held is not None:
        return held
    try:
        with open(os.path.join(path, ".git"), encoding="utf-8", errors="replace") as fh:
            line = fh.readline().strip()
    except OSError:
        return ("skip-not-orphan", "no readable .git file")
    if not line.startswith("gitdir: "):
        return ("skip-not-orphan", ".git is not a gitdir pointer")
    gd = line[len("gitdir: "):].strip()
    if os.path.exists(gd if os.path.isabs(gd) else os.path.join(path, gd)):
        return ("skip-not-orphan", "its git dir still exists; git owns this tree")
    records = []
    for rec in _orphan_archive_records(ctx, path):
        tar = rec.get("tar")
        if not isinstance(tar, str) or not os.path.isfile(tar):
            continue
        try:
            if os.path.getsize(tar) > 0:
                records.append(rec)
        except OSError:
            continue
    if not records:
        return ("skip-no-archive", "no verified archive recorded by worktree-reaper.py")
    # Read the tree before the fingerprint: a nested linked worktree, an
    # unreadable folder or a cross-volume entry is a keep either way.
    try:
        entries(path, ctx)
    except Kept as kept:
        return (kept.tag, kept.reason)
    real = os.path.realpath(path)
    fp, stale = None, False
    for rec in records:
        fp = fp if fp is not None else tree_fingerprint(real)
        if rec.get("fingerprint") == fp:
            pinned = _reaper_pin_verdict(real)
            if pinned is not None:
                return pinned
            return None
        stale = True
    if stale:
        return ("skip-changed", "the tree changed since worktree-reaper.py archived it")
    return ("skip-no-archive", "no verified archive recorded by worktree-reaper.py")


# ASK-7790. Temp folders that named tests and scripts make, each with the repo file
# that makes it. On 2026-12-22 the temp folder held 18,615 entries; these prefixes
# were over 10,000 of them, and no rule matched any. A prefix is listed only with
# its creator: the reclaim test fails when that file is gone or no longer carries
# the prefix, so a rename drops the row instead of leaving a match nobody owns.
TEST_TEMP_PREFIXES = (
    ("mcpsql-", "q-system/.q-system/tests/test_destructive_op_mcp_sql.py"),
    ("rtflags-", "q-system/.q-system/tests/test_destructive_op_runtime_flags.py"),
    ("fleetprefix-", "q-system/.q-system/tests/test_destructive_op_fleet_prefix.py"),
    ("argvspell-", "q-system/.q-system/tests/test_guard_argv_spellings.py"),
    ("mrs-home-", "q-system/.q-system/scripts/test_memory_ruling_select.py"),
    ("ecl-home-", "q-system/.q-system/scripts/test_enforcement_claim_lint.py"),
    ("ecl-root-", "q-system/.q-system/scripts/test_enforcement_claim_lint.py"),
    ("started-window-", "q-system/.q-system/scripts/test/test_started_window_evidence.py"),
    ("arm-new-jobs-", "q-system/.q-system/scripts/test/test-updater-arms-new-jobs.py"),
    ("kipi-model-gate-pytest-", "plugins/kipi-core/voiceloop/model_gate.py"),
    ("kipi-triage-health-suite-", "q-system/.q-system/tests/test_linear_triage_health.py"),
    ("ask777-guard-", "q-system/.q-system/tests/test_token_guard_subagent_reset.py"),
    ("headless-conn-", "q-system/.q-system/tests/test_headless_connectors.py"),
    ("rlg-", "q-system/.q-system/scripts/test_ruling_lands_gate.py"),
    ("mtr-home-", "q-system/.q-system/scripts/test_memory_triage.py"),
    ("mtr-code-", "q-system/.q-system/scripts/test_memory_triage.py"),
    ("mre-home-", "q-system/.q-system/scripts/test_memory_rule_enforcement.py"),
    ("mre-ahome-", "q-system/.q-system/scripts/test_memory_rule_enforcement.py"),
    ("mre-mut-", "q-system/.q-system/scripts/test_memory_rule_enforcement.py"),
    ("fleet-door-test-", "q-system/.q-system/scripts/fleet_door.py"),
    ("pr-restack-", "q-system/.q-system/scripts/pr-restack.py"),
    ("pytest-of-gate-", "q-system/.q-system/scripts/capability-gate.py"),
)
TEST_TEMP_RE = r"^(?:%s)" % "|".join(re.escape(p) for p, _ in TEST_TEMP_PREFIXES)
# model_gate.py names its folder after the pytest process that owns it.
_PID_NAMED_RE = re.compile(r"^kipi-model-gate-pytest-([0-9]+)$")


def test_temp_gate(ctx, path):
    """tmp-test-prefixes: keep a folder that holds a .git anywhere (a test repo or
    a registered worktree; git, not this rule, decides those), and a pid-named
    folder whose pid still runs. The age and live-census gates run before this."""
    m = _PID_NAMED_RE.match(os.path.basename(path))
    if m and _pid_alive(int(m.group(1))):
        return ("skip-pid-live", "its creator pid %s is running" % m.group(1))
    return holds_git_gate(ctx, path)


def is_git_here(dirs, files):
    """True when a folder with these entries is a checkout or a bare repo.

    One answer for every rule: a bare repo has no .git, so each gate that looked
    for that name alone deleted its unpushed commits (ASK-7790 follow-up)."""
    return (any(n.lower() == ".git" for n in dirs) or any(n.lower() == ".git" for n in files)
            or ("HEAD" in files and "objects" in dirs and "refs" in dirs))


def git_place(path):
    """Where `path` holds git, relative to it, or None. A folder that cannot be
    listed is not an answer here: unlock_unless_git() opens it and asks again."""
    for root, dirs, files in os.walk(path, followlinks=False):
        if is_git_here(dirs, files):
            return os.path.relpath(root, path)
    return None


def holds_git_gate(ctx, path):
    """Keep a target that holds git at any depth."""
    at = git_place(path)
    return None if at is None else ("skip-git", "holds a .git or a bare repo at %s" % at)


def no_git_gate(ctx, path):
    """tmp-no-git: pass an empty or known-shape folder with no git and no secret.

    ASK-7562 (2026-12-24): 71 of the tmp.XXXXXX folders had no git, 1.09 GB, and
    waited 6 h under low disk and 7 days in the daily run. Nothing in them can be a
    repo's only copy. But no commit speaks for a folder without git, so only an
    empty folder or a measured NO_GIT_SHAPES layout passes; a document, mail, media,
    export or unknown name stays for tmp-mktemp-shell, unchanged. What cannot be
    read keeps the folder: a .git out of reach is not proof of no git.
    """
    verdict = holds_git_gate(ctx, path)
    if verdict is not None:
        return verdict
    secret, shut = None, []
    for root, dirs, files in os.walk(path, followlinks=False, onerror=shut.append):
        for name in files:
            full = os.path.join(root, name)
            if is_secret(full):
                secret = secret or full
    if shut:
        return ("skip-unreadable", "cannot read all of it: %s" % shut[0])
    if secret is not None:
        return ("skip-secret", "holds %s" % secret)
    try:
        names = os.listdir(path)
    except OSError as err:
        return ("skip-unreadable", "cannot read all of it: %s" % err)
    if names and not is_no_git_shape(names):
        return ("skip-other-shape", "its names are not an empty folder or a NO_GIT_SHAPES shape")
    return None


OPENCODE_TMP_DAYS = 1.0     # the daily run's age for an entry of T/opencode


def new_copy_gate(ctx, path):
    """Keep an entry put here recently, whatever its mtimes say: cp -Rp and tar
    carry old ones over. ctime cannot be set. Shared by opencode-tmp and the
    ticket rule."""
    try:
        idle = (ctx.now - os.lstat(path).st_ctime) / DAY
    except OSError as e:
        return ("skip-unreadable", str(e))
    # The same bound as the run's own age gate (PR 1476 review: six hours in both runs
    # let the daily one take a tree copied seven hours ago).
    if idle < (LOW_DISK_IDLE_DAYS if ctx.trigger == "floor" else OPENCODE_TMP_DAYS):
        return ("skip-new-copy", "old mtimes, but put here %.1fh ago" % (idle * 24))
    return None


def opencode_tmp_gate(ctx, path):
    """opencode-tmp: keep an entry that was put there within the run's age bound, and
    one that holds git for the daily run's day in both runs."""
    verdict = new_copy_gate(ctx, path)
    if verdict is not None:
        return verdict
    idle = min((ctx.now - os.lstat(path).st_ctime) / DAY, (ctx.now - newest_mtime(path)) / DAY)
    if idle < OPENCODE_TMP_DAYS and git_place(path) is not None:
        return ("skip-git", "holds git and is under a day old")
    return None


TICKET_SCRATCH_RE = r"(?i:(?<![^\W\d_])ask[-_]?[0-9]{3,5}(?![0-9]))"
# Folders of our own runs, by name: a mktemp or mkdtemp ending, or a review name typed by
# hand. A dry run of 2026-12-29 found 6,187 of them idle, 1.35 GB. Not a name that ends
# in the user's id, nor an app's: those are standing places, and an idle one is in use.
OLD_SCRATCH_RE = TICKET_SCRATCH_RE + (
    r"|^(?!(?:com\.|claude-|cc-|tmux-|ccd-|chief-pw-sockets))"
    r"(?!.*[.-]%d$)(?:.*\.[A-Za-z0-9]{4,10}$|.*-[a-z0-9_]{8}$"
    r"|(?:rev|review|rv|pr|bt)[-_]?[0-9]|rev$|rev-|chiefrev|alice-|sana[0-9]"
    r"|kipi-|pyc-|mut-|repro)" % os.getuid())


def old_scratch_gate(ctx, path):
    """Keep a new copy, and leave a plain mktemp folder to its own rules."""
    verdict = new_copy_gate(ctx, path)
    if verdict is not None:
        return verdict
    if (re.match(r"^tmp\.[A-Za-z0-9]{6,}$", os.path.basename(path))
            and git_place(path) is None):
        return ("skip-other-rule", "a tmp.X folder without git is for tmp-no-git and tmp-mktemp-shell")
    return None


SAVE_STORE = "the save store"        # in Ctx.failed: a name, never a path


def _log_kept(ctx, rule, path, kept):
    ctx.bump(rule.name, kept.tag)
    if kept.tag == "skip-store-down":
        # One state, one line, however many folders wait for it. Each stays, and the
        # next run that can write the store takes it (ASK-7790).
        ctx.store_waiting += 1
        if ctx.store_down is None:
            ctx.store_down = kept.reason
            ctx.log("save-store", path, "note", reason=kept.reason, tag=kept.tag)
            # A broken store is a defect: one alert until a run can write it (PR 1518
            # review: the run looked clean for ever). A full disk is only a log line.
            if not any(os.strerror(c) in kept.reason for c in (errno.ENOSPC, errno.EDQUOT)):
                ctx.failed[SAVE_STORE] = kept.reason
        return
    ctx.log(rule.name, path, "skip", reason=kept.reason, tag=kept.tag)
    if (getattr(rule, "proven", False)
            and kept.tag in ("skip-unsaved", "skip-save-too-big", "skip-no-room",
                             "skip-secret", "skip-unreadable")):
        ctx.unsaved.append("%s: %s" % (path, kept.reason))


def _first_line(path):
    """The first line of a regular file, or "". A path in it goes to os calls, so a line
    with a NUL is "" too: one such file stopped the whole run, and a fifo hung it."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return ""
        with open(path, encoding="utf-8", errors="replace") as fh:
            line = fh.readline().strip()
    except OSError:
        return ""
    return "" if "\0" in line else line


def keep_marker(ctx, folder):
    """Why a .scratch-keep-until marker holds `folder`, or None.

    The date is YYYY-MM-DD and holds through that local day. A marker we cannot
    parse keeps too: a person asked for a keep, and a bad date is not permission
    to guess one.
    """
    marker = os.path.join(folder, KEEP_MARKER)
    if not os.path.lexists(marker):
        return None
    line = _first_line(marker)
    try:
        when = time.strptime(line, "%Y-%m-%d")
    except ValueError:
        return "%s is not a YYYY-MM-DD date" % KEEP_MARKER
    end = time.mktime((when.tm_year, when.tm_mon, when.tm_mday + 1,
                       0, 0, 0, 0, 0, -1))
    if ctx.now < end:
        return "%s holds the folder through %s" % (KEEP_MARKER, line)
    return None


def kept_until(ctx, folder):
    """The gate's answer when a keep marker is in folder or in any folder above it. One walk
    for every gate: the copy in one gate left the other blind to a marker on the whole
    scratchpad (review, 2026-12-23)."""
    while folder != os.path.dirname(folder):
        reason = keep_marker(ctx, folder)
        if reason is not None:
            return ("skip-kept-until", reason)
        folder = os.path.dirname(folder)
    return None


def tool_output_gate(ctx, path):
    """opencode-tool-output: from 100 MB the rule's one hour is enough; a small
    printed output waits LOW_DISK_IDLE_DAYS. The live census keeps an open one."""
    try:
        size = os.lstat(path).st_size
    except OSError as e:
        return ("skip-unreadable", str(e))
    if size >= TOOL_OUTPUT_HUGE:
        return None
    age = (ctx.now - newest_mtime(path)) / DAY
    if age >= LOW_DISK_IDLE_DAYS:
        return None
    return ("skip-young", "%.1fh old, under %d MB" % (
        age * 24, TOOL_OUTPUT_HUGE // (1024 * 1024)))


def _gitdir_target(dotgit):
    """The target of a .git file, relative to that file's folder, or None."""
    line = _first_line(dotgit)
    if not line.startswith("gitdir:"):
        return None
    target = line[len("gitdir:"):].strip()
    if not target:
        return None
    if not os.path.isabs(target):
        target = os.path.join(os.path.dirname(dotgit), target)
    return target


def _worktree_using(admin):
    """The worktree that uses this .git/worktrees/<name> folder, or None.

    The tree must point back here. A copied repo carries the original's worktree
    list, and those trees use the original (2026-12-23: the first real run removed
    a repo and left its worktree in the next folder without one)."""
    link = os.path.join(admin, "gitdir")
    dotgit = _first_line(link)
    if not dotgit:
        # Damaged, so it cannot say that no tree uses this repo: the repo stays.
        return "unknown: %s is damaged" % link if os.path.lexists(link) else None
    dotgit = os.path.join(admin, dotgit)        # git 2.48 can write it relative
    back = _gitdir_target(dotgit)
    if back is None or os.path.realpath(back) != os.path.realpath(admin):
        return None
    return os.path.realpath(os.path.dirname(dotgit))


_LOCK_FLAGS = (getattr(stat, "UF_IMMUTABLE", 0) | getattr(stat, "UF_APPEND", 0)
               | getattr(stat, "SF_IMMUTABLE", 0) | getattr(stat, "SF_APPEND", 0))


def _locked_against_deletion(st):
    return bool(getattr(st, "st_flags", 0) & _LOCK_FLAGS)


# own_tree for tmp-mktemp-shell: mktemp_shell_gate asked git about the HEAD commit of a
# linked worktree at the top or one level down. The files are proven here, because git
# says "clean" of a file its index is told to skip.
ONE_DOWN = "one-down"


def entries(top, ctx, own_tree=False):
    """{relative path: lstat} for every non-folder under top, links not followed.

    Anything that cannot be read, listed or written is a keep, as is anything
    locked against deletion or on another volume. A .git FILE whose git dir
    lives outside top is a linked worktree, and worktree-reaper.py owns that
    decision, except when own_tree=True and it is directly in top: that is the
    caller's own linked tree. own_tree=ONE_DOWN also takes one in a folder directly
    in top. Any deeper .git file is still a stop.
    """
    found = {}
    walk_errors = []

    def onerror(exc):
        walk_errors.append(exc)

    try:
        top_st = os.lstat(top)
    except OSError as e:
        raise Kept("skip-unreadable", "cannot lstat %s: %s" % (top, e))
    if _locked_against_deletion(top_st):
        raise Kept("skip-unreadable", ". is locked against deletion")
    if not stat.S_ISDIR(top_st.st_mode) or stat.S_ISLNK(top_st.st_mode):
        raise Kept("skip-unreadable", "%s is not a folder" % top)
    real_top = os.path.realpath(top)
    for root, dirs, files in os.walk(top, onerror=onerror, followlinks=False):
        if not os.access(root, os.R_OK | os.W_OK | os.X_OK):
            raise Kept("skip-unreadable", "%s is not readable, writable and searchable" % root)
        dirs.sort()
        files.sort()
        for name in dirs + files:
            full = os.path.join(root, name)
            try:
                st = os.lstat(full)
            except OSError as e:
                raise Kept("skip-unreadable", "cannot lstat %s: %s" % (full, e))
            rel = os.path.relpath(full, top)
            if _locked_against_deletion(st):
                raise Kept("skip-unreadable", "%s is locked against deletion" % rel)
            if st.st_dev != top_st.st_dev:
                raise Kept("skip-unreadable", "%s is on another volume" % rel)
            if stat.S_ISDIR(st.st_mode):
                continue
            if name.lower() == ".git" and stat.S_ISREG(st.st_mode):
                target = _gitdir_target(full)
                if target is not None and os.path.exists(target):
                    real = os.path.realpath(target)
                    outside = real != real_top and not real.startswith(real_top + os.sep)
                    # A submodule's git dir is under modules/, with branches of its own.
                    own = own_tree and (root == top or (
                        own_tree == ONE_DOWN and os.path.dirname(root) == top
                        and os.path.basename(os.path.dirname(real)) == "worktrees"))
                    if outside and not own:
                        why = "holds a worktree whose git dir is outside at %s" % rel
                        ctx.kept_git.append("%s: %s" % (top, why))
                        raise Kept("skip-worktree", why)
            if name == "gitdir" and os.path.basename(os.path.dirname(root)) == "worktrees":
                tree = _worktree_using(root)
                if tree is not None and not (tree + os.sep).startswith(real_top + os.sep):
                    why = "holds the repo of a worktree outside it, %s" % tree
                    ctx.kept_git.append("%s: %s" % (top, why))
                    raise Kept("skip-worktree", why)
            found[rel] = st
    if walk_errors:
        raise Kept("skip-unreadable", "cannot list %s: %s" % (top, walk_errors[0]))
    return found


def _blob_id(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).digest()


def _stream_id(fh, size):
    """The git blob id of an open file of `size` bytes, or None when it holds another
    number of bytes. In pieces: a save may hold a file larger than the free memory."""
    digest, read = hashlib.sha1(b"blob %d\0" % size), 0
    for chunk in iter(lambda: fh.read(1 << 20), b""):
        digest.update(chunk)
        read += len(chunk)
    return digest.digest() if read == size else None


def content_id(full, st):
    """The git blob id of one entry: streamed bytes for a file, target text for a
    symlink, None for anything else. A file that changes size while it is read is
    not the file that was proven."""
    if stat.S_ISLNK(st.st_mode):
        try:
            return _blob_id(os.fsencode(os.readlink(full)))
        except OSError as e:
            raise Kept("skip-unreadable", "cannot read link %s: %s" % (full, e))
    if not stat.S_ISREG(st.st_mode):
        return None
    try:
        with open(full, "rb") as fh:
            cid = _stream_id(fh, st.st_size)
    except OSError as e:
        raise Kept("skip-unreadable", "cannot read %s: %s" % (full, e))
    if cid is None:
        raise Kept("skip-changed", "%s changed while it was read" % full)
    return cid


def _fleet_repos(ctx):
    """The repos under ~/projects with a .git directory, listed once per run."""
    if ctx.fleet_repos is None:
        import glob
        found = []
        for pattern in (os.path.join(ctx.home, "projects", "*"),
                        os.path.join(ctx.home, "projects", "*", "projects", "*")):
            found.extend(glob.glob(pattern))
        ctx.fleet_repos = [repo for repo in sorted(set(found))
                           if os.path.isdir(repo) and os.path.isdir(os.path.join(repo, ".git"))]
    return ctx.fleet_repos


GITHUB_URL = re.compile(r"(?:https|ssh)://(?:[^@/]*@)?github\.com(?::[0-9]+)?/"
                        r"|(?:[^@/:]*@)?github\.com:", re.I)


def _github_remotes(repo):
    """The remotes of `repo` that are on GitHub, or None when git cannot list them.

    One place that counts, not a list of addresses that do not: this machine has more
    names than a list can hold. Every fleet remote was on GitHub on 2026-12-23, and
    what any other remote holds is saved. git resolves the url, so an insteadOf
    rewrite is seen."""
    out, rc = _git_out(repo, "remote")
    if rc != 0:
        return None
    names = []
    known = [n for n in out.split("\n") if n]
    for name in known:
        # refs/remotes/a/* also matches the refs of a remote named a/b.
        if not any(n.startswith(name + "/") for n in known):
            url, rc = _git_out(repo, "ls-remote", "--get-url", name)
            if rc == 0 and GITHUB_URL.match(url.strip()):
                names.append(name)
    return names


def _rev_list_ids(repo, revisions):
    """(object ids, None) from git rev-list --objects for revisions, or
    (None, why) when git fails or times out. One proof for held_objects and for
    the saves step's fresh view of origin."""
    cmd = ["git", "--no-replace-objects", "-C", repo, "rev-list", "--objects",
           "--no-object-names"] + list(revisions)
    why = None
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        why = "git rev-list timed out after 120 s"
    except OSError as e:
        why = "cannot run git rev-list: %s" % e
    if why is None and r.returncode != 0:
        detail = (r.stderr or r.stdout).strip()
        why = "git rev-list exited %d" % r.returncode
        if detail:
            why += ": " + detail
    if why is not None:
        return None, why
    ids = set()
    for line in r.stdout.splitlines():
        line = line.strip()
        if len(line) == 40:
            try:
                ids.add(bytes.fromhex(line))
            except ValueError:
                pass
    return ids, None


def _plain_git_env():
    """The environment for a git question: no caller GIT_* setting can redirect it,
    and a config elsewhere cannot add objects (ASK-7562, 2026-12-23)."""
    env = dict((name, value) for name, value in os.environ.items()
               if not name.startswith("GIT_"))
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
    return env


def _held_ids(ctx, repos):
    """The loop held_objects and held_for_packs share: ids reachable from a GitHub
    remote ref of each repo, and a note when git cannot answer."""
    held = set()
    for repo in repos:
        remotes = _github_remotes(repo)
        if remotes is None:
            ctx.log("held-objects", repo, "note", reason="%s: git cannot list its remotes" % repo)
        if not remotes:
            continue
        revisions = ["--glob=refs/remotes/%s/*" % name for name in remotes]
        ids, why = _rev_list_ids(repo, revisions)
        if why is not None:
            ctx.log("held-objects", repo, "note", reason=("%s: %s" % (repo, why))[:500])
            continue
        held |= ids
    return held


def held_objects(ctx):
    """Once per run: the ids reachable from refs/remotes/<name>/* of the GitHub remotes
    of every fleet repo.

    A repo whose git call fails or times out adds nothing and gets a note in the log,
    so its files count as not held. The test is reachability from a remote ref, not
    "git has the object".
    """
    if ctx.held_ids is not None:
        return ctx.held_ids
    ctx.held_ids = _held_ids(ctx, _fleet_repos(ctx))
    return ctx.held_ids


def _pack_repo_borrows(repo):
    """True for a repo whose object store can hold borrowed objects, or whose
    alternate list cannot be read: its remote refs must not vouch for a pack.

    A real project that borrowed from the scratch folder once "held" what only
    that folder had (ASK-7562, 2026-12-23). A missing info folder is not a borrow.
    """
    dotgit = os.path.join(repo, ".git")
    objects = os.path.join(dotgit, "objects")
    info = os.path.join(objects, "info")
    for folder in (repo, dotgit, objects, info):
        if os.path.lexists(folder) and not os.access(folder, os.R_OK | os.X_OK):
            return True
    return os.path.lexists(os.path.join(info, "alternates"))


def held_for_packs(ctx):
    """The ids that vouch for a pack: held_objects minus every repo that borrows.

    When no repo borrows, this is exactly held_objects(ctx), computed once. The
    answer is memoized on the context because each pack asks separately.
    """
    cached = getattr(ctx, "pack_held_ids", None)
    if cached is not None:
        return cached
    repos = _fleet_repos(ctx)
    borrowing = set(repo for repo in repos if _pack_repo_borrows(repo))
    if not borrowing:
        held = held_objects(ctx)
    else:
        held = _held_ids(ctx, [repo for repo in repos if repo not in borrowing])
    ctx.pack_held_ids = held
    return held


class _GitIndexError(Exception):
    pass


def _run_git(args, input_text=None, env=None):
    """One git call for the pack proof. stdout is never kept; the answer is the exit."""
    kwargs = dict(cwd="/", env=env or _plain_git_env(), stdout=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL, timeout=900)
    if input_text is None:
        kwargs["stdin"] = subprocess.DEVNULL
    else:
        kwargs.update(input=input_text, text=True)
    return subprocess.run(args, **kwargs)


def _index_line_id(line):
    """(lowercase hex, raw id) of one `git show-index` line, or raise _GitIndexError."""
    parts = line.split()
    if len(parts) < 2 or not parts[0].isdigit():
        raise _GitIndexError()
    try:
        text = parts[1].decode("ascii")
    except UnicodeDecodeError:
        raise _GitIndexError()
    if len(text) != 40:
        raise _GitIndexError()
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        raise _GitIndexError()
    return text.lower(), raw


def _show_index_ids(idx):
    """Yield the ids `git show-index` reads from idx. The output is a temporary file,
    so a large pack's index is never held whole in memory."""
    try:
        src = open(idx, "rb")
    except OSError:
        raise _GitIndexError()
    try:
        out = tempfile.TemporaryFile()
    except OSError:
        src.close()
        raise _GitIndexError()
    with src, out:
        try:
            done = subprocess.run(["git", "show-index"], cwd="/", env=_plain_git_env(),
                                  stdin=src, stdout=out, stderr=subprocess.DEVNULL, timeout=900)
        except (OSError, subprocess.SubprocessError):
            raise _GitIndexError()
        if done.returncode != 0:
            raise _GitIndexError()
        out.seek(0)
        for line in out:
            yield _index_line_id(line)


def pack_only_here(ctx, path, st):
    """Sorted 40-hex ids in the pack at path that held_for_packs lacks, or None.

    Git re-hashes the pack through verify-pack first. Any git failure, a malformed
    index, a changed pack, or more than 200000 missing objects is no answer.
    """
    if not path.endswith(".pack"):
        return None
    idx = path[:-len(".pack")] + ".idx"
    try:
        idx_st = os.lstat(idx)
    except OSError:
        return None
    if not stat.S_ISREG(idx_st.st_mode):
        return None
    cache = getattr(ctx, "pack_asked", None)
    if cache is None:
        ctx.pack_asked = cache = {}
    key = (st.st_ino, st.st_size, st.st_mtime_ns)
    if path in cache and cache[path][:3] == key:
        return cache[path][3]
    try:
        done = _run_git(["git", "verify-pack", idx])
    except (OSError, subprocess.SubprocessError):
        done = None
    if done is None or done.returncode != 0:
        cache[path] = key + (None,)
        return None
    try:
        held = held_for_packs(ctx)
    except (OSError, subprocess.SubprocessError):
        cache[path] = key + (None,)
        return None
    missing = set()
    try:
        for _hex, raw in _show_index_ids(idx):
            if raw not in held:
                missing.add(raw)
                if len(missing) > 200000:
                    cache[path] = key + (None,)
                    return None
    except (_GitIndexError, OSError, subprocess.SubprocessError):
        cache[path] = key + (None,)
        return None
    try:
        now = os.lstat(path)
    except OSError:
        return None
    if not _same_entry(st, now):
        return None
    ids = sorted(raw.hex() for raw in missing)
    cache[path] = key + (ids,)
    return ids


def _open_for_owner(ctx, top):
    """Give the owner the read bits a test took away under top; the number changed.

    The proof comes after this, so nothing goes unread: what was shut is saved like the
    rest. A one byte file at mode 000 kept a folder of 2.5 GB (2026-12-23). A chmod moves
    the ctime, so the old one is kept: opening a file is not work on it."""
    count = 0
    for root, dirs, files in os.walk(top, followlinks=False):
        for name, want in [(d, 0o700) for d in dirs] + [(f, 0o400) for f in files]:
            full = os.path.join(root, name)
            try:
                st = os.lstat(full)
                if stat.S_ISLNK(st.st_mode) or st.st_mode & want == want:
                    continue
                os.chmod(full, stat.S_IMODE(st.st_mode) | want)
                ctx.opened[full] = (os.lstat(full).st_ctime_ns, st.st_ctime_ns)
                count += 1
            except OSError:
                pass
    return count


def _ctime_ns(ctx, full, st):
    """st's ctime, or the one from before this run opened the file, if only that moved it."""
    now, before = ctx.opened.get(full, (None, None))
    return before if st.st_ctime_ns == now else st.st_ctime_ns


def pytest_made(top):
    """made(rel folder) for prove_named: is that folder in one of pytest's own run folders?

    Nothing else is thrown away unsaved. A repo with made-up authors was too, for a day:
    a review found four ways it held our work (ASK-7790, 2026-12-23)."""
    top = os.path.abspath(top)
    return lambda rel: PYTEST_RUN_RE.search(os.path.normpath(os.path.join(top, rel))) is not None


def _twins(seen, save):
    """{rel: the first file in save with the same bytes and mode}, for every later one.

    A review folder of 2026-12-23 held one pack 8 times, so its save was planned at 9.89 GB
    to free 3.7 GB (ASK-7790). A twin goes into the tar as a hard link to the first."""
    first, twins = {}, {}
    for rel in sorted(save):
        st = seen[rel]
        if stat.S_ISREG(st.st_mode):
            same = first.setdefault((save[rel], stat.S_IMODE(st.st_mode)), rel)
            if same != rel:
                twins[rel] = same
    return twins


_ATTR_PRIVATE_CLONE = struct.pack("HHIIIII", 5, 0, 0, 0, 0, 0, 0x8 | 0x100 | 0x1000)


def _clone_facts(path):
    """(bytes only this file holds, clone id, files with that id) on APFS, else None.
    getattrlist(2): ATTR_CMNEXT_PRIVATESIZE, _CLONEID and _CLONE_REFCNT."""
    global _LIBC
    try:
        if _LIBC is None:
            _LIBC = ctypes.CDLL(None, use_errno=True)
        buf = ctypes.create_string_buffer(64)
        # 0x21: FSOPT_ATTR_CMN_EXTENDED, and a link is not followed.
        if _LIBC.getattrlist(os.fsencode(path), _ATTR_PRIVATE_CLONE, buf,
                             ctypes.c_size_t(64), ctypes.c_uint(0x21)) != 0:
            return None
    except (AttributeError, OSError):       # not a Mac
        return None
    return struct.unpack_from("=qQI", buf.raw, 4)


_LIBC = None


def freed_bytes(top, seen=None):
    """What deleting the folder top gives back; seen is what entries() found in it, if known. tree_bytes counts a clone in full each time: the folder of
    2026-12-23 was 20.4 GB there and 3.7 GB on the disk (ASK-7790).

    Clones count once when every one of them is in seen. When one is somewhere else, only the
    bytes that no other file shares count. A file with a name outside seen frees nothing."""
    if seen is None:
        seen = {}
        for root, _, files in os.walk(top, followlinks=False):
            for name in files:
                full = os.path.join(root, name)
                try:
                    seen[os.path.relpath(full, top)] = os.lstat(full)
                except OSError:
                    pass
    inodes, clones, total = {}, {}, 0
    for rel, st in seen.items():
        inodes.setdefault((st.st_dev, st.st_ino), [st.st_nlink, st, rel])[0] -= 1
    for names_outside, st, rel in inodes.values():
        if names_outside > 0:
            continue
        once = st.st_blocks * 512
        facts = _clone_facts(os.path.join(top, rel)) if stat.S_ISREG(st.st_mode) else None
        if facts is None:
            total += once
        elif facts[2] < 2:
            total += facts[0]
        else:
            group = clones.setdefault(facts[1], [facts[2], 0, once])
            group[0] -= 1
            group[1] += facts[0]
    return total + sum(alone if outside > 0 else once for outside, alone, once in clones.values())


def _compressed_size(top, seen, save, limit):
    """Bytes the regular files of save compress to; counting stops over limit."""
    comp, total = zlib.compressobj(1), 0
    for rel in sorted(save):
        if not stat.S_ISREG(seen[rel].st_mode):
            continue
        full = os.path.join(top, rel)
        try:
            with open(full, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    total += len(comp.compress(chunk))
                    if total > limit:
                        return total
        except OSError as e:
            raise Kept("skip-unreadable", "cannot read %s: %s" % (full, e))
    return total + len(comp.flush())


def check_save_pays(ctx, top, seen, save, nbytes, and_git=False):
    """Keep a folder whose save would not free space or would not fit.

    The only limits on a save (item 45): one over 1 MB takes at most half of what the
    delete gives back, and it leaves HARD_FLOOR_GB. Not the fleet's stop: the delete gives
    back more than the save took, and just above the stop a released folder stayed until the
    disk was worse (ASK-7790).

    Returns what the objects of git packs may take beside this save (and_git), under the same
    limit. Both count compressed: 30 MB of text once left a budget below zero, and one local
    commit kept the folder in every run (PR 1619 review)."""
    mb = 1024.0 * 1024.0
    if not save:
        return max(mb, nbytes / 2.0)
    twins = _twins(seen, save)
    save = dict((rel, cid) for rel, cid in save.items() if rel not in twins)
    raw = sum(seen[rel].st_size for rel in save)
    need = raw
    limit = nbytes / 2.0
    if and_git or raw > max(mb, limit):
        need = min(raw, _compressed_size(top, seen, save, max(mb, limit)))
        if raw > max(mb, limit) and need > limit:
            biggest = max(sorted(save), key=lambda rel: seen[rel].st_size)
            raise Kept("skip-save-too-big",
                       "deleting it frees %.1f MB, and a save of the %d files (%.1f MB) that only it has "
                       "would take over half of that; biggest: %s, %.1f MB"
                       % (nbytes / mb, len(save), raw / mb, biggest, seen[biggest].st_size / mb))
    free = free_gb(top)
    if free - need / GB < HARD_FLOOR_GB:
        raise Kept("skip-no-room",
                   "%.2f GB free, and a save of %.2f GB must leave %.2f GB"
                   % (free, need / GB, HARD_FLOOR_GB))
    return max(mb, limit) - need


def rebuilt(rel, seen, top):
    """True for a __pycache__ .pyc whose header still matches its source.

    The header's timestamp and size words must equal the source. A hash-based pyc
    (flags not 0) is saved: nothing here checks its hash. A short or unreadable pyc
    is saved.
    """
    parts = rel.split(os.sep)
    if len(parts) < 2 or parts[-2] != "__pycache__" or not parts[-1].endswith(".pyc"):
        return False
    source = os.path.join(*(parts[:-2] + [parts[-1].split(".", 1)[0] + ".py"]))
    if source not in seen or not stat.S_ISREG(seen[rel].st_mode):
        return False
    try:
        with open(os.path.join(top, rel), "rb") as fh:
            header = fh.read(16)
        st = os.lstat(os.path.join(top, source))
    except OSError:
        return False
    if len(header) < 16 or not stat.S_ISREG(st.st_mode):
        return False
    if header[4:8] != b"\0\0\0\0":
        return False
    mtime = int.from_bytes(header[8:12], "little")
    size = int.from_bytes(header[12:16], "little")
    return (mtime == (int(st.st_mtime) & 0xffffffff)
            and size == (st.st_size & 0xffffffff))


def _read_record(path):
    """{path in the package: {sha256 hex}} of one installed package's RECORD; {} if unreadable."""
    found = {}
    try:
        with open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            for row in csv.reader(fh):
                if len(row) < 2 or not row[1].startswith("sha256="):
                    continue
                name, encoded = row[0], row[1][len("sha256="):]
                if not encoded or name.startswith("/") or ".." in name:
                    continue
                digest = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).hex()
                found.setdefault(name, set()).add(digest)
    except (OSError, csv.Error, ValueError):
        return {}
    return found


def _from_index(site):
    """True when a uv cache links its public index entry to the package folder site.

    uv keeps <cache>/wheels-v6/pypi/<name>/<version>-<tags> as a link to
    <cache>/archive-v0/<id>. A wheel built here has its link in another folder than pypi."""
    site = os.path.realpath(site)
    store = os.path.dirname(site)
    if not re.match(r"^archive-v[0-9]+$", os.path.basename(store)):
        return False
    cache = glob.escape(os.path.dirname(store))
    for info in glob.glob(os.path.join(glob.escape(site), "*.dist-info")):
        name = re.sub(r"[-_.]+", "-", os.path.basename(info).split("-", 1)[0].lower())
        for link in glob.glob(os.path.join(cache, "wheels-v*", "pypi", glob.escape(name), "*")):
            if os.path.islink(link) and os.path.realpath(link) == site:
                return True
    return False


def _add_record(records, path):
    site = os.path.dirname(os.path.dirname(path))
    index = _from_index(site)
    for name, digests in _read_record(path).items():
        known = records.setdefault(name, {})
        for digest in digests:
            known[digest] = known.get(digest, False) or index


def package_records(ctx, top, seen):
    """[the Mac's own uv cache, the packages under top], each {path in the package:
    {sha256 hex: True if the public index has it}}.

    ASK-7562, 2026-12-23: certifi's public cacert.pem kept a 1.3 GB package cache on a full
    disk, and every venv and every pip or uv cache holds that file. The Mac's own cache is
    asked too: a run had taken certifi's record as a part of its own, and the file stayed.
    A direct_url.json says the package came from a folder, a file or a repository."""
    if getattr(ctx, "uv_records", None) is None:
        ctx.uv_records = {}
        for path in glob.glob(os.path.join(glob.escape(ctx.home), ".cache", "uv", "archive-v*",
                                           "*", "*.dist-info", "RECORD")):
            _add_record(ctx.uv_records, path)
    own = {}
    for rel, st in seen.items():
        folder, name = os.path.split(rel)
        if (name == "RECORD" and folder.endswith(".dist-info") and stat.S_ISREG(st.st_mode)
                and os.path.join(folder, "direct_url.json") not in seen):
            _add_record(own, os.path.join(top, rel))
    return [ctx.uv_records, own]


def from_package(top, rel, st, records):
    """Is this a file of a published package, by content? "index": the public index has it.
    "listed": a package's record names it with these bytes, so it is no secret of ours, but
    nothing says it can be downloaded again. None: neither."""
    if not stat.S_ISREG(st.st_mode):
        return None
    parts = rel.split(os.sep)
    tails = ["/".join(parts[i:]) for i in range(len(parts))]
    known = [record[tail] for tail in tails for record in records if tail in record]
    if not known:
        return None
    digest = hashlib.sha256()
    try:
        with open(os.path.join(top, rel), "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return None
    found = [each[digest.hexdigest()] for each in known if digest.hexdigest() in each]
    return None if not found else "index" if any(found) else "listed"


def prove(ctx, top, own_tree=False):
    """(seen, save): every entry under top, and the entries no remote holds.

    The 47355e15b caller's shape. prove_named() carries the third value; this
    drops it. With own_tree=True the proof answers for the files on disk only.
    It does not answer for the index, for a detached HEAD commit, or for what
    the tree's own git dir holds (reflog, rebase state). The caller saves those
    to a ref and a bundle first.
    """
    seen, save, _names = prove_named(ctx, top, own_tree=own_tree)
    return seen, save


def _unfinished_push(top, rel):
    """True for a file in the quarantine git keeps for a push until it completes.

    The sender still has every object there, so this repo never had it to save
    (ASK-7562, 2026-12-23, 1.2 GB in one unfinished push).
    """
    parts = rel.split(os.sep)
    for i in range(1, len(parts) - 1):
        if parts[i - 1] != "objects" or not QUARANTINE_PART_RE.match(parts[i]):
            continue
        git_dir = os.path.join(top, *parts[:i - 1])
        if os.path.isfile(os.path.join(git_dir, "HEAD")) and os.path.isdir(os.path.join(git_dir, "refs")):
            return True
    return False


def prove_named(ctx, top, own_tree=False, archived=(), made=None, no_save=(), git_packs=False):
    """(seen, save, names): every entry under top, what no remote or archive
    holds, and a name for every entry that is not in save.

    A rebuilt .pyc and a unix socket need no save. A secret file no remote holds is
    never archived: it keeps the whole folder, unless its bytes are the ones its
    package RECORD lists. made(rel folder) true (pytest_made) names the entry "test-made"
    before it is read or hashed; such files are deleted with the folder and never saved.
    names holds a 40 hex content id for a held or archived entry, "rebuilt" for a .pyc,
    "socket" for a socket, "package" for a published package file, "test-made", and
    "no-save" for what the owner's marker says needs none (no_save_parts), never for a
    secret file. A file whose bytes match an installed package's RECORD is "package"
    when the package can be downloaded again, so it needs no save. The same match for a
    package that cannot be downloaded again only means a secret name does not keep the
    folder: the file is still saved.
    A git pack is a file like any other, so it is saved, unless git_packs is true and
    pack_only_here() answered. Then only the objects GitHub lacks are saved, by
    save_git_only(), before the delete. The caution is because a rule that called one
    "held" lost the only copy in two reviews
    (rca-janitor-held-elsewhere-2026-12-23).

    With own_tree=True the proof answers for the files on disk only. It does not
    answer for the index, for a detached HEAD commit, or for what the tree's own
    git dir holds (reflog, rebase state). The caller saves those to a ref and a
    bundle first.
    """
    seen = entries(top, ctx, own_tree=own_tree)
    held = held_objects(ctx)
    archived = set(archived or ())
    save = {}
    names = {}
    records = package_records(ctx, top, seen)
    for rel in sorted(seen):
        st = seen[rel]
        if made is not None and made(os.path.dirname(rel) or "."):
            names[rel] = "test-made"
            continue
        if rebuilt(rel, seen, top):
            names[rel] = "rebuilt"
            continue
        if stat.S_ISSOCK(st.st_mode):
            names[rel] = "socket"
            continue
        if _no_save_reason(rel, no_save) is not None and (
                stat.S_ISLNK(st.st_mode) or not is_secret(rel)):
            names[rel] = "no-save"
            continue
        package = from_package(top, rel, st, records)
        if package == "index":
            names[rel] = "package"
            continue
        if (git_packs and stat.S_ISREG(st.st_mode) and st.st_size >= PACK_ASK_BYTES
                and TMP_PACK_RE.match(os.path.basename(rel))
                and _unfinished_push(top, rel)):
            names[rel] = "unfinished-push"
            continue
        if (git_packs and stat.S_ISREG(st.st_mode) and st.st_size >= PACK_ASK_BYTES
                and rel.endswith(".pack")
                and os.path.basename(os.path.dirname(rel)) == "pack"
                and pack_only_here(ctx, os.path.join(top, rel), st) is not None):
            names[rel] = "git-pack"
            continue
        # Every size is hashed: a save entry with no id could never be read back.
        cid = content_id(os.path.join(top, rel), st)
        if cid is not None and (cid in held or cid in archived):
            names[rel] = cid.hex()
            continue
        if not stat.S_ISLNK(st.st_mode) and is_secret(rel) and package is None:
            raise Kept("skip-secret",
                       "%s is a secret file no remote holds; it is never archived" % rel)
        save[rel] = cid
    return seen, save, names


def _same_entry(a, b, ignore_hardlink_ctime=False):
    if (a.st_mode, a.st_size, a.st_mtime_ns, a.st_ino) != (b.st_mode, b.st_size, b.st_mtime_ns, b.st_ino):
        return False
    if a.st_ctime_ns == b.st_ctime_ns:
        return True
    return ignore_hardlink_ctime and a.st_nlink > 1


def save_dir(ctx, top):
    """Where a save goes. Tests set JANITOR_HOME, so the store is a folder in the
    throwaway home. Otherwise it is the reaper's own salvage target."""
    if os.environ.get("JANITOR_HOME"):
        dest = os.path.join(ctx.home, ".local", "state", "kipi", "worktree-salvage")
        try:
            os.makedirs(dest, exist_ok=True)
        except OSError as e:
            raise Kept("skip-store-down", "cannot create salvage store %s: %s" % (dest, e))
        return dest
    if ctx.salvage_store is None:
        # _salvage_target memoizes its write probe in cfg. That probe can take 15
        # seconds, so a fresh cfg per folder would repeat it for every folder.
        try:
            _mod, reaper = _fleet_floor()
            cfg = reaper.load_config()
        except Exception as e:
            raise Kept("skip-store-down", "cannot find the salvage store: %s" % e)
        ctx.salvage_store = (reaper, cfg)
    reaper, cfg = ctx.salvage_store
    try:
        dest, why = reaper._salvage_target(cfg, top)
    except Exception as e:
        raise Kept("skip-store-down", "cannot find the salvage store: %s" % e)
    if not dest:
        raise Kept("skip-store-down", why)
    return dest


def _tar_name(top, save, prefix="scratch"):
    tail = top[-120:].replace("/", "_")
    digest = hashlib.sha1()
    digest.update(os.fsencode(top))
    for rel in sorted(save):
        cid = save[rel]
        digest.update(b"\0" + os.fsencode(rel) + b"\0")
        digest.update(b"none" if cid is None else cid.hex().encode("ascii"))
    return "%s__%s-%s.tar.gz" % (prefix, tail, digest.hexdigest()[:16])


def _tar_readback(path, directories=None):
    """{member name: content id} read back from a salvage tar. A hard link has the id of
    the earlier member it names (_twins). A directory is None: a save holds no folders.

    When directories is a set, the names of directory members go in it: a None
    id is allowed for those and for nothing else.
    """
    out = {}
    with tarfile.open(path, "r:gz") as tf:
        for member in tf.getmembers():
            if member.isfile():
                out[member.name] = _stream_id(tf.extractfile(member), member.size)
            elif member.issym():
                out[member.name] = _blob_id(os.fsencode(member.linkname))
            elif member.islnk():
                out[member.name] = out.get(member.linkname)
            else:
                out[member.name] = None
                if directories is not None and member.isdir():
                    directories.add(member.name)
    return out


def _listing_name(seen):
    """The listing member's name, moved off a tree entry of the same name."""
    stem = LISTING[:-len(".tsv")]
    name = LISTING
    while name in seen:
        stem += "_"
        name = stem + ".tsv"
    return name


def _listing_bytes(names):
    """One "<id or word>\t<json-escaped rel>" line per entry not in save."""
    return "".join("%s\t%s\n" % (names[rel], json.dumps(rel))
                   for rel in sorted(names)).encode("utf-8")


def _is_listing_member(name):
    return re.match(r"^\.kipi-names_*\.tsv$", name) is not None


def _save_plus_listing(readback, save):
    """True when readback is exactly save plus one regular listing member."""
    if not set(save).issubset(readback):
        return False
    if any(readback[rel] != cid for rel, cid in save.items()):
        return False
    extra = set(readback) - set(save)
    if len(extra) != 1:
        return False
    name = next(iter(extra))
    return _is_listing_member(name) and readback[name] is not None


def _drop_stale_parts(dest):
    """Unlink scratch parts a killed run left over a day ago.

    They are never a save: the folder is deleted only after the rename.
    """
    try:
        names = os.listdir(dest)
    except OSError as e:
        raise Kept("skip-store-down", "cannot list salvage store %s: %s" % (dest, e))
    cutoff = time.time() - DAY
    for name in names:
        if not (name.startswith("scratch__") and name.endswith(".part")):
            continue
        full = os.path.join(dest, name)
        try:
            st = os.lstat(full)
            if stat.S_ISREG(st.st_mode) and st.st_mtime < cutoff:
                os.unlink(full)
        except OSError:
            pass


def save_store_mb(ctx):
    """MB the scratch saves take, for the summary line, or None when unknown.

    No limit on the total: a save is smaller than the folder it lets go, so a full
    store only stopped the deletes that free the disk (ASK-7790: at 200 MB every
    rule on the proof would have stopped for good). A save leaves only through
    drop_saves, after proof that origin holds it or that it is old temp data. Asked
    only after a save looked for the store, so a run that saves nothing pays for no
    write probe."""
    if ctx.salvage_store is None and not os.environ.get("JANITOR_HOME"):
        return None
    try:
        dest = save_dir(ctx, ctx.home)
        return round(sum(os.path.getsize(os.path.join(dest, n)) for n in os.listdir(dest)
                         if n.startswith("scratch__")) / (1024.0 * 1024.0), 1)
    except (Kept, OSError):
        return None


SAVE_EXTENSIONS = (".tar.gz", ".tgz", ".bundle")
SAVE_TEMP_DAYS = 14.0
SAVE_TEMP_NAMES = ("scratch__", "orphan__")
SALVAGE_JSONL = "salvage.jsonl"
SALVAGE_REF_PREFIX = "refs/kipi-salvage/"
SALVAGE_AUTHOR = "kipi-salvage@localhost"
SAVE_TMP_VAR_RE = re.compile(r"^/private/var/folders/[^/]+/[^/]+/T(?:/|$)")


def _is_save_name(name):
    return name != SALVAGE_JSONL and name.endswith(SAVE_EXTENSIONS)


def _saved_sources(ctx):
    """file name -> the folder a janitor "saved" line says it came from."""
    cached = getattr(ctx, "save_sources", None)
    if cached is not None:
        return cached
    found = {}
    path = getattr(ctx, "log_path", None)
    if path:
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(rec, dict) or rec.get("action") != "saved":
                        continue
                    top, why = rec.get("path"), rec.get("reason")
                    if isinstance(top, str) and isinstance(why, str):
                        name = os.path.basename(why)
                        if _is_save_name(name):
                            found.setdefault(name, top)
        except OSError:
            pass
    ctx.save_sources = found
    return found


def _save_name_in_row(value, folder, names):
    """The direct child of folder that a row value names, or None."""
    if not isinstance(value, str) or not value:
        return None
    cleaned = value.rstrip("/")
    name = os.path.basename(cleaned)
    if name not in names:
        return None
    if cleaned in (name, "." + os.sep + name):
        return name
    if os.path.dirname(os.path.realpath(os.path.expanduser(cleaned))) != os.path.realpath(folder):
        return None
    return name


def _row_link_names(rec, folder, names):
    """Every value of a row that names a save file directly in folder."""
    linked = []
    for value in rec.values():
        name = _save_name_in_row(value, folder, names)
        if name is not None:
            linked.append(name)
    return sorted(set(linked))


def _read_salvage_rows(folder):
    """(rows, error). A row that cannot be read leaves every save unproven."""
    path = os.path.join(folder, SALVAGE_JSONL)
    rows = []
    try:
        fh = open(path, encoding="utf-8")
    except FileNotFoundError:
        return rows, ""
    except OSError as e:
        return None, "cannot read salvage.jsonl: %s" % e
    try:
        with fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except ValueError as e:
                    return None, "cannot read salvage.jsonl: %s" % e
                if not isinstance(rec, dict):
                    return None, "cannot read salvage.jsonl: a row is not an object"
                rows.append(rec)
    except OSError as e:
        return None, "cannot read salvage.jsonl: %s" % e
    return rows, ""


def _save_groups(folder, names):
    """[(file names, rows)] of the saves in folder. Rows join the files they name."""
    parent = dict((name, name) for name in names)

    def find(name):
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    rows, error = _read_salvage_rows(folder)
    if rows is None:
        return [([name], []) for name in sorted(names)], error
    attached = dict((name, []) for name in names)
    for rec in rows:
        linked = _row_link_names(rec, folder, names)
        if not linked:
            continue
        for name in linked[1:]:
            union(linked[0], name)
        for name in linked:
            attached[name].append(rec)
    grouped = {}
    for name in sorted(names):
        grouped.setdefault(find(name), []).append(name)
    out = []
    for members in grouped.values():
        members = sorted(members)
        recs = []
        for name in members:
            for rec in attached[name]:
                if not any(rec is old for old in recs):
                    recs.append(rec)
        out.append((members, recs))
    out.sort(key=lambda pair: pair[0][0])
    return out, ""


def _cat_file_types(repo, ids):
    """{object id: type} for the ids git has, or None when git cannot answer."""
    ids = sorted(set(ids))
    if not ids:
        return {}
    data = "".join("%s\n" % oid for oid in ids)
    cmd = ["git", "--no-replace-objects", "-C", repo, "cat-file",
           "--batch-check=%(objectname) %(objecttype)"]
    try:
        r = subprocess.run(cmd, input=data, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    found = {}
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            found[parts[0]] = parts[1]
    if any(oid not in found for oid in ids):
        return None
    return found


def _origin_views(ctx):
    """Once per run and repo: {repo: head ids from ls-remote}, None when the
    fresh view failed. The ids on origin are cached beside it."""
    cached = getattr(ctx, "save_origin_views", None)
    if cached is not None:
        return cached
    views = {}
    origin_ids = set()
    for repo in _fleet_repos(ctx):
        remotes = _github_remotes(repo)
        if remotes is None:
            views[repo] = None
            continue
        heads = set()
        ok = True
        for name in remotes:
            _out, rc = _git_out(repo, "fetch", "--quiet", "--no-prune", name)
            if rc != 0:
                ok = False
                break
            out, rc = _git_out(repo, "ls-remote", "--heads", name)
            if rc != 0:
                ok = False
                break
            for line in out.splitlines():
                parts = line.split()
                if len(parts) < 2 or not parts[1].startswith("refs/heads/"):
                    continue
                if len(parts[0]) != 40:
                    ok = False
                    break
                try:
                    bytes.fromhex(parts[0])
                except ValueError:
                    ok = False
                    break
                heads.add(parts[0].lower())
            if not ok:
                break
        if not ok:
            views[repo] = None
            continue
        types = _cat_file_types(repo, heads)
        if types is None or any(types.get(head) != "commit" for head in heads):
            views[repo] = None
            continue
        if heads:
            ids, why = _rev_list_ids(repo, sorted(heads))
            if why is not None:
                views[repo] = None
                continue
            origin_ids |= ids
        views[repo] = heads
    ctx.save_origin_views = views
    ctx.save_origin_ids = origin_ids
    return views


def _origin_ids(ctx):
    _origin_views(ctx)
    return ctx.save_origin_ids


def _commit_author_email(repo, oid):
    cmd = ["git", "--no-replace-objects", "-C", repo, "show", "-s", "--format=%ae", oid]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _bundle_head_ids(path):
    """The heads a bundle names, or None when git cannot list them."""
    try:
        r = subprocess.run(["git", "bundle", "list-heads", path],
                           capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    heads = []
    for line in r.stdout.splitlines():
        if not line.strip() or line.startswith("-"):
            continue
        parts = line.split()
        if len(parts) < 2 or len(parts[0]) != 40:
            return None
        try:
            bytes.fromhex(parts[0])
        except ValueError:
            return None
        heads.append(parts[0].lower())
    return heads


def _bundle_on_origin(ctx, heads):
    """True when the bundle's heads and everything only they reach are on origin.

    A reaper salvage commit is not on a remote by design, so its own commit is
    allowed and its files are judged as blobs.
    """
    if not heads:
        return False, "the bundle names no head"
    repos = _fleet_repos(ctx)
    if not repos:
        return False, "no fleet repo has its head"
    views = _origin_views(ctx)
    origin_ids = ctx.save_origin_ids
    saw_repo = False
    last = "no fleet repo has its head"
    for repo in repos:
        types = _cat_file_types(repo, heads)
        if types is None or any(types.get(head) != "commit" for head in heads):
            continue
        saw_repo = True
        origin_heads = views.get(repo)
        if origin_heads is None:
            last = "%s: origin could not be read" % repo
            continue
        revisions = list(heads)
        if origin_heads:
            revisions += ["--not"] + sorted(origin_heads)
        ids, why = _rev_list_ids(repo, revisions)
        if why is not None:
            last = "%s: %s" % (repo, why)
            continue
        hexids = sorted(oid.hex() for oid in ids)
        types = _cat_file_types(repo, hexids)
        if types is None:
            last = "%s: git cannot type its objects" % repo
            continue
        unique = None
        for oid in hexids:
            kind = types.get(oid)
            if kind == "tree":
                continue
            if kind == "blob":
                if bytes.fromhex(oid) not in origin_ids:
                    unique = "blob %s is not on origin" % oid
                    break
            elif kind == "commit":
                if _commit_author_email(repo, oid) == SALVAGE_AUTHOR:
                    continue
                unique = "commit %s is not on origin" % oid
                break
            else:
                unique = "%s object %s is not on origin" % (kind or "unknown", oid)
                break
        if unique is None:
            return True, "every bundle head is on origin"
        last = unique
    if not saw_repo:
        return False, "no fleet repo has its head"
    return False, last


def _read_save_group(folder, names):
    facts = {"readable": True, "archives": {}, "bundles": {},
             "has_bundle": False, "why": []}
    for name in names:
        path = os.path.join(folder, name)
        if name.endswith(".bundle"):
            facts["has_bundle"] = True
            heads = _bundle_head_ids(path)
            if heads is None:
                facts["readable"] = False
                facts["why"].append("%s: cannot read bundle heads" % name)
            else:
                facts["bundles"][name] = heads
            continue
        try:
            directories = set()
            members = _tar_readback(path, directories)
        except Exception as e:
            facts["readable"] = False
            facts["why"].append("%s: cannot read archive: %s" % (name, str(e)[:200]))
        else:
            facts["archives"][name] = (members, directories)
    return facts


def _group_elsewhere(ctx, folder, names, facts):
    if not facts["readable"]:
        return False, "; ".join(facts["why"]) or "a save cannot be read"
    origin_ids = None
    for name in names:
        if name in facts["bundles"]:
            ok, why = _bundle_on_origin(ctx, facts["bundles"][name])
            if not ok:
                return False, "%s: %s" % (name, why)
            continue
        if origin_ids is None:
            origin_ids = _origin_ids(ctx)
        members, directories = facts["archives"][name]
        for member, cid in members.items():
            if _is_listing_member(member):
                continue
            if cid is None:
                if member in directories:
                    continue
                return False, "%s: %s cannot be read" % (name, member)
            if cid not in origin_ids:
                return False, "%s: %s is not on origin" % (name, member)
    return True, "every file is on origin"


def _path_under(path, base):
    if not base:
        return False
    p = os.path.realpath(path).casefold()
    b = os.path.realpath(base).casefold()
    return p == b or p.startswith(b + os.sep)


def _save_origin_is_temp(ctx, source):
    if not isinstance(source, str) or not source:
        return False
    path = os.path.realpath(source)
    # First, so a save from the home folder stays wherever that home lies. A test's
    # throwaway home sits in the machine's temp folder: /tmp on a GitHub runner, where
    # the bases below called it temp and the save was deleted (PR 1552, verify).
    if _path_under(path, getattr(ctx, "home", None)):
        return False
    bases = [getattr(ctx, "systmp", None), getattr(ctx, "claudetmp", None),
             getattr(ctx, "tmp", None),
             os.path.join(getattr(ctx, "tmp", "") or "", "T"),
             "/tmp", "/private/tmp"]
    if any(_path_under(path, base) for base in bases):
        return True
    return SAVE_TMP_VAR_RE.match(path) is not None


def _row_source_for(folder, name, rows, names):
    for rec in rows:
        if name not in _row_link_names(rec, folder, names):
            continue
        tree = rec.get("tree")
        if isinstance(tree, str) and tree:
            return tree
    return None


def _save_source(ctx, folder, name, rows, names, saved):
    if name in saved:
        return saved[name]
    source = _row_source_for(folder, name, rows, names)
    if source is not None:
        return source
    # A scratch name carries the end of the original path, and only these two
    # starts say which temp root it came from. The 120 character cut can hide
    # the start, and then the source is unknown.
    if name.startswith("scratch___private_tmp_"):
        return "/private/tmp"
    if name.startswith("scratch___private_var_folders_"):
        rest = name[len("scratch___private_var_folders_"):]
        parts = rest.split("_")
        if len(parts) >= 3 and parts[2] == "T":
            return "/private/var/folders/%s/%s/T" % (parts[0], parts[1])
        return None
    return None


# An object, a pack, a bundle, or anything else in a git folder's object store. HEAD, config
# and refs hold no commit: 53 saves (142 MB) of tests' empty repos counted as git data, so
# none of them would ever have left (ASK-7562, 2026-12-24). A loose object counts wherever
# it lies: a save has no HEAD beside it when a remote holds that file, and 23 saves were
# read as free of git data for that.
GIT_DATA_RE = re.compile(
    r"(?i)\.(?:bundle|pack)$"
    r"|(?:^|/)objects/[0-9a-f]{2}/(?:[0-9a-f]{38}|[0-9a-f]{62})$"
    r"|(?:^|/)\.git/(?:.*/)?(?:objects/(?!info/)|lfs/).")


def _git_markers(files):
    """The files of an archive that may hold a commit no remote has."""
    return [name for name in files if GIT_DATA_RE.search(name)]


def _group_temp(ctx, folder, names, rows, stats, facts):
    if facts["has_bundle"]:
        return False, "the save holds a bundle"
    if not facts["readable"]:
        return False, "; ".join(facts["why"]) or "a save cannot be read"
    saved = _saved_sources(ctx)
    for name in names:
        # Only what the sweeps of temp folders saved. tree__ is a work tree, and one
        # under /private/tmp is still that: its save stays for good.
        if not name.startswith(SAVE_TEMP_NAMES):
            return False, "%s is no temp folder's save" % name
        st = stats.get(name)
        if st is None:
            return False, "%s cannot be read" % name
        # macOS deletes the originals after 3 untouched days; 14 days is the age
        # this file already uses for an old lock.
        now = getattr(ctx, "now", time.time())
        if (now - st.st_mtime) / DAY <= SAVE_TEMP_DAYS:
            return False, "%s is younger than %g days" % (name, SAVE_TEMP_DAYS)
        source = _save_source(ctx, folder, name, rows, names, saved)
        if source is None:
            return False, "%s: the folder it came from is unknown" % name
        if not _save_origin_is_temp(ctx, source):
            return False, "%s came from %s, not a temp folder" % (name, source)
    markers = []
    for members, directories in facts["archives"].values():
        markers.extend(_git_markers(m for m in members if m not in directories))
    if markers:
        return False, "%s holds git data" % markers[0]
    return True, "a temp folder's save, over 14 days old, with no git data"


def _same_save_stat(before, after):
    return (before.st_ino, before.st_size, before.st_mtime_ns) == (
        after.st_ino, after.st_size, after.st_mtime_ns)


def _append_drop_row(folder, names, case, nbytes, why):
    """Append the drop row and fsync it. False means nothing may be unlinked."""
    rec = {"dropped": list(names), "case": case, "bytes": nbytes,
           "ts": time.strftime("%Y%m%dT%H%M%S"), "why": why}
    path = os.path.join(folder, SALVAGE_JSONL)
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    except (OSError, TypeError, ValueError) as e:
        return False, "cannot write salvage.jsonl: %s" % e
    return True, ""


def _delete_bundle_refs(ctx, folder, names, rows):
    """After an elsewhere delete, drop the reaper's ref only while it still
    points at the commit its row names."""
    bundles = set(name for name in names if name.endswith(".bundle"))
    if not bundles:
        return
    names = set(names)
    done = set()
    for rec in rows:
        linked = set(_row_link_names(rec, folder, names))
        if not linked & bundles:
            continue
        ref, commit = rec.get("ref"), rec.get("commit")
        if not isinstance(ref, str) or not ref.startswith(SALVAGE_REF_PREFIX):
            continue
        if not isinstance(commit, str) or len(commit) != 40 or ref in done:
            continue
        for repo in _fleet_repos(ctx):
            out, rc = _git_out(repo, "rev-parse", "--verify", ref)
            if rc == 0 and out.strip() == commit:
                _git_out(repo, "update-ref", "-d", ref, commit)
                done.add(ref)
                break


SAVE_CASES = ("elsewhere", "temp", "would-drop elsewhere", "would-drop temp", "kept")


def _saves_summary(tally):
    summary = {}
    for case in SAVE_CASES:
        if case not in tally:
            continue
        count, nbytes = tally[case]
        summary[case] = {"saves": count,
                         "mb": round(nbytes / (1024.0 * 1024.0), 1)}
    return summary


def _save_log(ctx, path, action, nbytes=0, reason="", **more):
    """A save's log line is best effort: one bad group never ends the run."""
    try:
        ctx.log("saves", path, action, nbytes, reason=reason, **more)
    except Exception:
        pass


def _save_verdict(ctx, folder, members, rows, stats, facts):
    """(case, why) by the first matching case."""
    for name, (found, directories) in facts["archives"].items():
        # The record of a folder that went without a save (ASK-7790), or an empty tar.
        # With no file to look up, "every file is on origin" was true of nothing.
        if not any(m for m in found if m not in directories and not _is_listing_member(m)):
            return "kept", "%s holds no file, only the record of what went" % name
    elsewhere, why_elsewhere = _group_elsewhere(ctx, folder, members, facts)
    if elsewhere:
        return "elsewhere", why_elsewhere
    temp, why_temp = _group_temp(ctx, folder, members, rows, stats, facts)
    if temp:
        return "temp", why_temp
    return "kept", "not elsewhere: %s; not temp: %s" % (why_elsewhere, why_temp)


def _delete_save(ctx, folder, members, rows, stats, case, nbytes, reason):
    """(action, case, reason) after the row and the unlink. A change keeps it."""
    for name in members:
        try:
            now_st = os.lstat(os.path.join(folder, name))
        except OSError:
            return "kept", "kept", "a save changed after it was read"
        if not _same_save_stat(stats[name], now_st):
            return "kept", "kept", "a save changed after it was read"
    wrote, why_row = _append_drop_row(folder, members, case, nbytes, reason)
    if not wrote:
        return "kept", "kept", why_row
    errors = []
    for name in members:
        try:
            os.unlink(os.path.join(folder, name))
        except OSError as e:
            errors.append("%s: %s" % (name, e))
    if errors:
        return "kept", "kept", "cannot unlink: %s" % "; ".join(errors)
    if case == "elsewhere":
        _delete_bundle_refs(ctx, folder, members, rows)
    return "drop", case, reason


def drop_saves(ctx, apply):
    """Give the salvage store an exit, one save (a group of files) at a time.

    Elsewhere first, then temp, then kept. The salvage.jsonl row is written and
    fsynced before any unlink; a failed row or a changed file keeps the group.
    """
    tally = {}
    try:
        folder = save_dir(ctx, ctx.home)
    except Exception as e:
        _save_log(ctx, "", "kept", reason="cannot find the save store: %s" % e,
                  age_days=0)
        ctx.saves = {}
        return {}
    try:
        listing = os.listdir(folder)
    except OSError as e:
        _save_log(ctx, folder, "kept", reason="cannot list the save store: %s" % e,
                  age_days=0)
        ctx.saves = {}
        return {}
    names = {}
    stats = {}
    for name in listing:
        if not _is_save_name(name):
            continue
        full = os.path.join(folder, name)
        try:
            st = os.lstat(full)
        except OSError:
            names[name] = full
            stats[name] = None
            continue
        if stat.S_ISREG(st.st_mode):
            names[name] = full
            stats[name] = st
    groups, rows_error = _save_groups(folder, set(names))
    now = getattr(ctx, "now", time.time())
    for members, rows in groups:
        first = names[members[0]]
        known = [stats[name] for name in members if stats.get(name) is not None]
        nbytes = sum(st.st_size for st in known)
        oldest = min([st.st_mtime for st in known] or [now])
        age_days = round(max(0.0, (now - oldest) / DAY), 1)
        action, case, reason = "kept", "kept", ""
        try:
            if rows_error:
                reason = rows_error
            elif any(stats.get(name) is None for name in members):
                reason = "a save file cannot be read"
            else:
                facts = _read_save_group(folder, members)
                case, reason = _save_verdict(ctx, folder, members, rows, stats, facts)
                if case != "kept":
                    if apply:
                        action, case, reason = _delete_save(
                            ctx, folder, members, rows, stats, case, nbytes, reason)
                    else:
                        action = "would-drop"
        except Exception as e:
            case, action = "kept", "kept"
            reason = "error: %s" % str(e)[:300]
        extra = {"age_days": age_days}
        if case != "kept":
            extra["case"] = case
        _save_log(ctx, first, action, nbytes, reason=reason, **extra)
        final_case = {"kept": "kept", "would-drop": "would-drop " + case}.get(action, case)
        count, total = tally.get(final_case, (0, 0))
        tally[final_case] = (count + 1, total + nbytes)
    ctx.saves = _saves_summary(tally)
    return ctx.saves


def _write_new_tar(top, save, final, listing_name=None, listing_data=b"", twins=()):
    part = "%s.%d-%s.part" % (final, os.getpid(), uuid.uuid4().hex[:8])
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(part, flags, 0o600)
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            os.close(fd)
            raise
        with os.fdopen(fd, "wb") as raw:
            with tarfile.open(fileobj=raw, mode="w:gz") as tf:
                if listing_name is not None:
                    info = tarfile.TarInfo(listing_name)
                    info.size = len(listing_data)
                    info.mode = 0o600
                    info.mtime = 0
                    tf.addfile(info, io.BytesIO(listing_data))
                for rel in sorted(save):
                    if rel in twins:
                        info = tf.gettarinfo(os.path.join(top, rel), arcname=rel)
                        info.type, info.linkname, info.size = tarfile.LNKTYPE, twins[rel], 0
                        tf.addfile(info)
                    else:
                        tf.add(os.path.join(top, rel), arcname=rel, recursive=False)
                    # Only _twins decides what is a link: tarfile would link two names of
                    # one inode, and those can have been proven apart.
                    tf.inodes.clear()
            raw.flush()
            os.fsync(raw.fileno())
        expected = dict(save)
        if listing_name is not None:
            expected[listing_name] = _blob_id(listing_data)
        if _tar_readback(part) != expected:
            raise Kept("skip-unsaved", "the salvage tar does not read back what was proven")
        os.rename(part, final)
    except Kept:
        try:
            os.unlink(part)
        except OSError:
            pass
        raise
    except (OSError, tarfile.TarError) as e:
        try:
            os.unlink(part)
        except OSError:
            pass
        # part itself, so a store with no write permission, or no room in it.
        down = (getattr(e, "filename", None) == part
                or getattr(e, "errno", None) in (errno.ENOSPC, errno.EDQUOT, errno.EROFS))
        raise Kept("skip-store-down" if down else "skip-unsaved",
                   "cannot write salvage tar %s: %s" % (final, e))


def save_proven(ctx, top, seen, save, prefix="scratch", names=None):
    """Write exactly what prove() marked and return the tar path.

    With names=None the tar holds exactly save, as in 47355e15b. A names dict,
    even an empty one, adds the listing member. An existing tar is accepted
    when it holds exactly save or save plus one listing member. An empty save
    needs no tar and returns None, unless something goes unsaved on its owner's word: then
    the tar holds the names. A non-scratch prefix is the reaper's own
    archive. Finished tars already in the store are left alone; only a stale scratch part is
    dropped.
    """
    unsaved = "no-save" in (names or {}).values()
    if not save and not unsaved:
        return None
    records = None
    for rel in save:
        if not os.path.islink(os.path.join(top, rel)) and is_secret(rel):
            if records is None:
                records = package_records(ctx, top, seen)
            if from_package(top, rel, seen[rel], records) is None:
                raise Kept("skip-secret",
                           "%s is a secret file no remote holds; it is never archived" % rel)
    dest = save_dir(ctx, top)
    # The names too: the next box at this path is another box.
    named = dict(save, **{LISTING: _blob_id(_listing_bytes(names))}) if unsaved else save
    final = os.path.join(dest, _tar_name(top, named) if prefix == "scratch"
                         else _tar_name(top, save, prefix))
    if os.path.lexists(final):
        try:
            existing = _tar_readback(final)
        except Exception as e:
            raise Kept("skip-unsaved", "cannot read existing salvage tar %s: %s" % (final, e))
        if existing != save and not _save_plus_listing(existing, save):
            raise Kept("skip-unsaved",
                       "existing salvage tar %s does not read back what was proven" % final)
        return final
    if prefix == "scratch":
        _drop_stale_parts(dest)
    if names is None:
        _write_new_tar(top, save, final, twins=_twins(seen, save))
    else:
        _write_new_tar(top, save, final, _listing_name(seen), _listing_bytes(names),
                       twins=_twins(seen, save))
    return final


def _index_is_exactly(idx, expected):
    """True when show-index names exactly the expected raw ids, each once."""
    found = set()
    lines = _show_index_ids(idx)
    close = getattr(lines, "close", None)
    try:
        for _hex, raw in lines:
            if raw not in expected or raw in found:
                return False
            found.add(raw)
    except (_GitIndexError, OSError, subprocess.SubprocessError):
        return False
    finally:
        if close is not None:
            close()
    return found == expected


def save_git_only(ctx, top, seen, names, limit):
    """Save, in a tar of their own, the pack objects GitHub does not hold.

    Returns the tar path, or None when no pack has a missing object. Every doubt is
    Kept: the pack is read back from the new pack alone before the caller deletes.
    """
    try:
        packs = []
        for rel in sorted(names or {}):
            if names[rel] != "git-pack":
                continue
            full = os.path.join(top, rel)
            if rel not in seen:
                raise Kept("skip-changed", "%s can no longer be proven" % rel)
            ids = pack_only_here(ctx, full, seen[rel])
            if ids is None:
                raise Kept("skip-changed", "%s can no longer be proven" % rel)
            if ids:
                packs.append((rel, full, ids))
    except Kept:
        raise
    except (OSError, subprocess.SubprocessError) as e:
        raise Kept("skip-unsaved", "cannot save what only the git packs have: %s" % e)
    if not packs:
        return None
    try:
        work = tempfile.mkdtemp(prefix="kipi-git-only-")
    except OSError as e:
        raise Kept("skip-unsaved", "cannot make a work folder for git packs: %s" % e)
    try:
        made = []
        total = 0
        for n, (rel, full, ids) in enumerate(packs):
            folder = os.path.join(work, "save", str(n))
            os.makedirs(folder)
            objects = os.path.dirname(os.path.dirname(full))
            env = _plain_git_env()
            env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = objects
            repo = os.path.join(work, "repo%d" % n)
            check = os.path.join(work, "check%d" % n)
            for command in (["git", "init", "-q", "--bare", repo],
                            ["git", "init", "-q", "--bare", check]):
                if _run_git(command).returncode != 0:
                    raise Kept("skip-unsaved", "cannot prepare a git repo to save %s" % rel)
            done = _run_git(["git", "--git-dir", repo, "pack-objects", "-q",
                             os.path.join(folder, "only-here")],
                            input_text="\n".join(ids) + "\n", env=env)
            if done.returncode != 0:
                raise Kept("skip-unsaved", "cannot pack what only %s has" % rel)
            found = []
            for name in os.listdir(folder):
                candidate = os.path.join(folder, name)
                if (name.startswith("only-here-") and name.endswith(".pack")
                        and stat.S_ISREG(os.lstat(candidate).st_mode)):
                    found.append(candidate)
            if len(found) != 1:
                raise Kept("skip-unsaved", "the pack of what only %s has was not written" % rel)
            pack_path = found[0]
            if _run_git(["git", "--git-dir", check, "index-pack", pack_path]).returncode != 0:
                raise Kept("skip-unsaved",
                           "the pack of what only %s has does not read back" % rel)
            idx = pack_path[:-len(".pack")] + ".idx"
            if _run_git(["git", "verify-pack", idx]).returncode != 0:
                raise Kept("skip-unsaved",
                           "the pack of what only %s has does not read back" % rel)
            if not _index_is_exactly(idx, set(bytes.fromhex(x) for x in ids)):
                raise Kept("skip-unsaved",
                           "the pack of what only %s has does not read back" % rel)
            # The refs and logs that name these commits are small files, saved with the rest.
            with open(os.path.join(folder, "README.txt"), "w",
                      encoding="utf-8", errors="surrogateescape") as fh:
                fh.write("The %d objects of %s that were not on GitHub.\n"
                         "Restore: git init x; git -C x unpack-objects < only-here-*.pack\n"
                         % (len(ids), full))
            size = os.lstat(pack_path).st_size
            made.append((rel, pack_path, size))
            total += size
        mb = 1024.0 * 1024.0
        if total > limit:
            biggest = max(made, key=lambda item: item[2])
            raise Kept("skip-save-too-big",
                       "what only its git packs have (%.1f MB) is more than the %.1f MB a save may take: "
                       "half of what the delete frees, minus the other files; biggest: %s, %.1f MB"
                       % (total / mb, max(limit, 0) / mb, biggest[0], biggest[2] / mb))
        free = free_gb(top)
        if free - total / GB < HARD_FLOOR_GB:
            raise Kept("skip-no-room",
                       "%.2f GB free, and a save of %.2f GB must leave %.2f GB"
                       % (free, total / GB, HARD_FLOOR_GB))
        save = {}
        save_root = os.path.join(work, "save")
        for root, dirs, files in os.walk(save_root, followlinks=False):
            dirs.sort()
            for name in sorted(files):
                full_file = os.path.join(root, name)
                st = os.lstat(full_file)
                if not stat.S_ISREG(st.st_mode):
                    continue
                rel_file = os.path.relpath(full_file, save_root)
                save[rel_file] = content_id(full_file, st)
        dest = save_dir(ctx, top)
        final = os.path.join(dest, _tar_name(top, save))
        if os.path.lexists(final):
            try:
                existing = _tar_readback(final)
            except Exception as e:
                raise Kept("skip-unsaved", "cannot read existing salvage tar %s: %s" % (final, e))
            if existing == save:
                return final
            raise Kept("skip-unsaved",
                       "existing salvage tar %s does not read back what was proven" % final)
        _drop_stale_parts(dest)
        _write_new_tar(save_root, save, final)
        return final
    except Kept:
        raise
    except (OSError, subprocess.SubprocessError) as e:
        raise Kept("skip-unsaved", "cannot save what only the git packs have: %s" % e)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def check_unchanged(ctx, top, seen, own_tree=False):
    """Raise Kept skip-changed if any entry is not exactly what was proven."""
    now = entries(top, ctx, own_tree=own_tree)
    if set(now) != set(seen) or any(not _same_entry(seen[rel], now[rel]) for rel in seen):
        raise Kept("skip-changed", "the folder changed after it was proven")


CONTENTS_NAMES = 20


def log_contents(ctx, rule, top):
    """One line, before the delete, that says what a folder with no save held.

    On 2026-12-23 two runs deleted 196 folders and the log had only path, size and
    age, so for 12 of them nobody could say what they were (ASK-7790). Names only.
    None from a folder with a secret file, or with a part that cannot be read, where a
    secret may be."""
    count, names, git, secret, shut = 0, [], False, False, []
    for root, dirs, files in os.walk(top, followlinks=False, onerror=shut.append):
        dirs.sort()
        git = git or is_git_here(dirs, files)
        secret = secret or any(is_secret(n) for n in dirs + files)
        count += len(files)
        for n in sorted(files)[:CONTENTS_NAMES - len(names)]:
            names.append(os.path.relpath(os.path.join(root, n), top))
    more = {"files": count, "git": git, "secret": secret, "unread": len(shut)}
    if not secret and not shut:
        more["names"] = names
    ctx.log(rule.name, top, "contents", **more)


def delete_proven(top, seen):
    """Unlink the proven entries, checking each one again, then rmdir folders.

    A top-level .git goes last: if a later entry has changed, the tree is still
    a repository git can read.
    """
    for rel in sorted(seen, key=lambda rel: (rel == ".git", rel)):
        full = os.path.join(top, rel)
        try:
            st = os.lstat(full)
        except OSError as e:
            if e.errno == errno.ENOENT:
                raise Kept("skip-changed", "%s vanished before it was unlinked" % rel)
            raise Kept("skip-unreadable", "cannot lstat %s: %s" % (full, e))
        if not _same_entry(seen[rel], st, ignore_hardlink_ctime=True):
            raise Kept("skip-changed", "%s changed before it was unlinked" % rel)
        os.unlink(full)
    for root, _dirs, _files in os.walk(top, topdown=False, followlinks=False):
        try:
            os.rmdir(root)
        except OSError as e:
            if e.errno in (errno.ENOTEMPTY, errno.EEXIST):
                raise Kept("skip-changed", "%s is not empty" % root)
            if e.errno == errno.ENOENT:
                continue
            raise


def _still_idle(ctx, rule, top):
    """Read the clock from disk again. The gate has the age of the first look, and a file
    written before the proof is part of what was proven, so neither saw it (a review lost
    one that way, 2026-12-23). Newer than the first look means somebody is at work."""
    clock = getattr(rule, "clock", None)
    if clock is not None and clock(ctx, top) > ctx.newest:
        raise Kept("skip-changed", "something in it changed after this run first looked at it")


def save_and_delete(ctx, rule, top, seen, save, names=None, own_tree=False, git_limit=0):
    """The janitor's order: save, log, gate again, prove unchanged, delete."""
    _still_idle(ctx, rule, top)         # here too: a save for nothing takes room in the store
    if "git-pack" in (names or {}).values():
        git_final = save_git_only(ctx, top, seen, names, git_limit)
        if git_final is not None:
            ctx.log(rule.name, top, "saved", reason=git_final)
            ctx.store_works = True
    final = save_proven(ctx, top, seen, save, names=names)
    if final is not None:
        ctx.log(rule.name, top, "saved", reason=final)
        ctx.store_works = True
    else:
        log_contents(ctx, rule, top)
    # A session can have ended at prove() time and come back while the tar was
    # written. Re-read liveness before the gate decides.
    ctx._sessions = False
    ctx._short_live_ids = None
    if rule.gate is not None:
        verdict = rule.gate(ctx, top)
        if verdict is not None:
            raise Kept(verdict[0], verdict[1])
    if getattr(rule, "archived", None):
        fresh = _fresh_archive_ids(ctx, top)
        held = held_objects(ctx)
        archive_only = []
        for rel in sorted(names or {}):
            value = names[rel]
            if not isinstance(value, str) or len(value) != 40:
                continue
            try:
                cid = bytes.fromhex(value)
            except ValueError:
                continue
            if cid not in held:
                archive_only.append((rel, cid))
        for rel, cid in archive_only:
            if cid not in fresh:
                raise Kept("skip-unsaved",
                           "the reaper's archive no longer reads back: %s" % rel)
    check_unchanged(ctx, top, seen, own_tree=own_tree)
    _still_idle(ctx, rule, top)
    delete_proven(top, seen)


def _set_aside(linked, st, value):
    """True when this file has a second name, so its dates may be another folder's work.

    Two packs in an idle folder were hard links to the packs of a main repo, and git there
    renewed their dates every few minutes: 0.75 GB stayed for days (ASK-7790, 2026-12-23).

    An inode has one set of dates and bytes. Judge it once, and only when every name is here."""
    if stat.S_ISDIR(st.st_mode) or st.st_nlink < 2:
        return False
    entry = linked.setdefault((st.st_dev, st.st_ino), [st.st_nlink, 0, value])
    entry[1] += 1
    return True


def _all_names_here(linked):
    """What _set_aside kept, of the files whose every name was met in this walk.

    A missing name means another folder can still use the inode, so this walk must not count it."""
    return [value for nlink, met, value in linked.values() if met >= nlink]


def _written_after(ctx, path, marker, stamp_ns):
    """The first entry under path, folders aside, that changed after the marker, or None.
    A folder that cannot be opened is the proof's to judge: a refusal here kept every
    marked folder with a test's locked fixture in it."""
    linked = {}
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            full = os.path.join(root, name)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            if full == marker:
                continue
            value = None
            if not stat.S_ISDIR(st.st_mode) and _ctime_ns(ctx, full, st) > stamp_ns:
                value = os.path.relpath(full, path)
            if _set_aside(linked, st, value):
                continue
            if value is not None:
                return value
    return next((value for value in _all_names_here(linked) if value is not None), None)


NO_SAVE_LINE = re.compile(r"^no-save(?: ([^:]+))?:[ \t]*(\S.*)$")
NO_SAVE_BYTES = 64 * 1024


def _in_pad(path, pad):
    """True for an absolute path, or a file:// one, in the scratchpad pad. All else is outside."""
    path = path.strip().strip('"')
    path = path[len("file://"):] if path.startswith("file:///") else path
    return os.path.isabs(path) and "\0" not in path and \
        os.path.realpath(path).startswith(os.path.realpath(pad) + os.sep)


def _git_points_out(gitdir, pad):
    """What ties the git folder gitdir to a repo outside the scratchpad pad, or None.

    Read as text: git would run what a stranger's config names. What cannot be read counts
    as outside. The clone line in the log is for a clone whose remote was removed."""
    def read(name):
        try:
            with open(os.path.join(gitdir, name), encoding="utf-8", errors="replace") as fh:
                return fh.read()
        except FileNotFoundError:
            return None

    try:
        config = read("config")
        if config is None:
            return "%s has no config" % gitdir
        if re.search(r"\[include|insteadof", config, re.I):
            return "%s takes settings from elsewhere" % gitdir
        found = re.findall(r"url[ \t]*=(.*)", config + "\n" + (read("config.worktree") or ""), re.I)
        found += re.findall(r"\tclone: from (.*)", read("logs/HEAD") or "")
        found += [line.split()[-1] for line in (read("FETCH_HEAD") or "").splitlines() if line.strip()]
        for name, base in (("objects/info/alternates", "objects"), ("commondir", "")):
            found += [os.path.join(gitdir, base, line)
                      for line in (read(name) or "").splitlines() if line.strip()]
    except OSError as e:
        return "%s cannot be read: %s" % (gitdir, e)
    return next(("%s comes from %s" % (gitdir, value.strip()) for value in found
                 if not _in_pad(value, pad)), None)


def _repo_points_out(folder, top, pad):
    """_git_points_out for every repo in folder, and for one that folder is a part of."""
    def ask(root, dirs, files):
        if ".git" in files or ".git" in dirs:
            dotgit = os.path.join(root, ".git")
            target = dotgit if ".git" in dirs else _gitdir_target(dotgit)
            if target is None or not os.path.isdir(target) or not _in_pad(target, pad):
                return "%s belongs to a repo outside the scratchpad" % root
            return _git_points_out(target, pad)
        return _git_points_out(root, pad) if is_git_here(dirs, files) else None

    above, shut = folder, []        # shut: what cannot be listed can hide a repo
    while above != top:
        above = os.path.dirname(above)
        for root, dirs, files in os.walk(above, onerror=shut.append):
            why = ask(root, dirs, files)
            if why is not None:
                return why
            break
    for root, dirs, files in os.walk(folder, followlinks=False, onerror=shut.append):
        why = ask(root, dirs, files)
        if why is not None:
            return why
    return "%s cannot be read" % shut[0].filename if shut else None


def no_save_parts(ctx, rule, path):
    """[(part of path, reason)] that the owner's release marker says need no save.

    1.8 GB of made-up test data stayed after its release: only that folder had it, so a save
    cost as much as the delete gave back. The founder: "I want to delete those" (2026-12-23).

    A line in the .scratch-released at the top of a scratchpad folder: "no-save: why" for all
    of it, or "no-save some/part: why". Only there: a marker deeper down can come with a
    clone or an archive. An empty marker, a line without a reason and any other text save
    first. So does a part that changed after the marker, and a part of a repo that came from
    outside the scratchpad: its commits can be the only copy of real work."""
    names = os.path.relpath(path, ctx.claudetmp).split(os.sep)
    if len(names) < 4 or names[0] == os.pardir or names[2] != "scratchpad":
        return []
    pad = os.path.join(ctx.claudetmp, *names[:3])
    top = os.path.join(pad, names[3])
    marker = os.path.join(top, RELEASE_MARKER)
    try:
        fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
                return []
            text = fh.read(NO_SAVE_BYTES).decode("utf-8", "replace")
    except OSError:
        return []
    out = []
    for part, reason in (m.groups() for m in map(NO_SAVE_LINE.match, text.splitlines()) if m):
        part = os.path.normpath(os.path.join(top, (part or ".").strip()))
        if (path + os.sep).startswith(part + os.sep):
            part = path         # the line covers all of path
        elif not part.startswith(path + os.sep):
            continue
        late = _written_after(ctx, part, marker, _ctime_ns(ctx, marker, st))
        why = ("%s was written after the marker" % late if late is not None
               else _repo_points_out(part, top, pad))
        if why is not None:
            ctx.log(rule.name, part, "note", reason="its no-save line is not used: %s" % why)
            continue
        out.append((os.path.relpath(part, path), reason.strip()[:200]))
    return out


def _no_save_reason(rel, no_save):
    return next((why for part, why in no_save
                 if part == "." or (rel + os.sep).startswith(part + os.sep)), None)


def _marked(ctx, path):
    """(path has its owner's release marker, the first entry newer than it or None)."""
    marker = os.path.join(path, RELEASE_MARKER)
    try:
        st = os.lstat(marker)
    except OSError:
        return False, None
    if not stat.S_ISREG(st.st_mode):
        return False, None
    return True, _written_after(ctx, path, marker, _ctime_ns(ctx, marker, st))


def released_scratch_gate(ctx, path):
    """scratch-released: is this folder of a session's scratchpad finished?

    The session rule keeps a live session's whole scratchpad. Its owner can say a folder
    is done with a .scratch-released marker that nothing was written after. Almost nobody
    did (3 of 91 folders on 2026-12-23), so 3 idle hours say it too (item 47). A process
    in the folder keeps it both ways: consider() asks the live census first."""
    held = kept_until(ctx, path)
    if held is not None:
        return held
    released, late = _marked(ctx, path)
    if released and late is None:
        return None
    idle = ctx.age_hours        # last_change, asked by consider()
    if idle < SCRATCH_IDLE_HOURS:
        if released:
            return ("skip-written-after-release",
                    "%s was written after the release marker" % late)
        return ("skip-unreleased", "no .scratch-released marker, and idle for %.1f of %g hours"
                % (idle, SCRATCH_IDLE_HOURS))
    if not ctx.switch_on("session_scratch_apply"):
        return ("skip-switch-off", "idle %.1fh, but session_scratch_apply is off" % idle)
    live = ctx.session_liveness()
    if live is None:
        return ("skip-session-unknown", "session liveness unknown: %s" % ctx.session_err)
    # /tmp is a link to /private/tmp, and a command line may use either.
    short = path[len("/private"):] if path.startswith("/private/tmp/") else path
    if short in live[1]:
        return ("skip-in-use", "a running command names it")
    # `python lane/w.py` or `-C lane` in the scratchpad: only the working folder has the full
    # path. The list is the whole machine's, so a short name can match by accident. That keeps
    # the folder: asking for a slash to avoid it let a served folder go (review, 2026-12-23).
    pad = os.path.dirname(path)
    if {_path_key(pad), _path_key(os.path.dirname(pad))} & ctx.live_set and re.search(
            r"(?<![\w./-])(?:\./)?(?:%s/)?%s(?![\w.-])"
            % (re.escape(os.path.basename(pad)), re.escape(os.path.basename(path))), live[1]):
        return ("skip-in-use", "a command running in the folder above names it")
    return None


def last_change(ctx, path, idle_hours=SCRATCH_IDLE_HOURS):
    """The newest change under path, links not followed, or the first one found that is
    under idle_hours old: more says nothing new. The full walk of every busy
    folder took 31 of the first 64 minutes of a low-disk run (2026-12-23).

    A file counts by ctime: an mtime can be set to the year 2255. A folder counts by the
    older of the two, so a chmod or a rename of it is not work (item 47)."""
    def stamp(full, st):
        return (min(st.st_mtime_ns, st.st_ctime_ns) if stat.S_ISDIR(st.st_mode)
                else _ctime_ns(ctx, full, st)) / 1e9
    recent = ctx.now - idle_hours * 3600
    try:
        newest = stamp(path, os.lstat(path))
    except OSError:
        newest = 0.0
    linked = {}
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            full = os.path.join(root, name)
            try:
                st = os.lstat(full)
            except OSError:
                st = None
            value = 0.0 if st is None else stamp(full, st)
            if st is not None and _set_aside(linked, st, value):
                continue
            newest = max(newest, value)
            if newest > recent:
                return newest
    return max([newest] + _all_names_here(linked))



# A run's folder is read right after the run or not at all: in three days of agents' commands
# one read a folder for its content, 7 seconds after its run (2026-12-24).
PYTEST_IDLE_HOURS = 1.0


def pytest_last_change(ctx, path):
    """last_change with this rule's own bound: with the 3 hours it stops at the first file
    under 3 hours old, and one of 2 hours would hide one of 5 minutes."""
    return last_change(ctx, path, PYTEST_IDLE_HOURS)


def pytest_run_gate(ctx, path):
    """Keep a run whose process lives, however long it has written nothing.

    pytest writes its process number into the run's .lock and removes the lock at its end.
    A killed run leaves it, and pytest then waits 3 days: 50 of 57 folders, 987 MB, had the
    number of a dead process (2026-12-24). No lock means the run ended by itself."""
    try:
        with open(os.path.join(path, ".lock")) as fh:
            pid, written = int(fh.read()), os.fstat(fh.fileno()).st_mtime
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        return ("skip-unreadable", "its lock names no process: %s" % e)
    if _wrote_the_lock(pid, written):
        return ("skip-live", "process %d still runs these tests" % pid)
    return None


RULES = [
    # 1 day, not 2: the 2026-09-10 burst was still "young" at the first live dry
    # run and the disk had 6 GB left. A mkdtemp dir a process still uses shows
    # up in the open-file census; one it merely remembers the path of and
    # revisits after a day is the accepted residual.
    Rule("tmp-mkdtemp", ["{TMP}/T"], match=r"^tmp[a-z0-9_]{6,}$", min_age_days=1,
         floor_min_age_days=2.0 / 24, unlock=UNLOCK_NO_GIT, proven=PROVEN_IF_GIT,
         note="python tempfile.mkdtemp leak; 2026-09-10 burst: 8,776 dirs, 16.7 GB"),
    # Before tmp-mktemp-shell, which sees the same folders and keeps every repo in them.
    # ASK-7562 (2026-12-24): 596 folders (1.64 GB) had git but no name in
    # TEST_REPO_SHAPES. The gate now asks the commits, not only the names.
    Rule("tmp-test-repos", ["{TMP}/T"], match=r"^tmp\.[A-Za-z0-9]{6,}$",
         min_age_days=LOW_DISK_IDLE_DAYS, floor_min_age_days=SCRATCH_IDLE_HOURS / 24,
         gate=test_repos_gate, unlock=True, clock=newest_written_or_ctime,
         note="ASK-7444/ASK-7562: made-up repos of shell tests; known shape or test-address commits"),
    Rule("tmp-pymp", ["{TMP}/T"], match=r"^pymp-", min_age_days=1,
         note="multiprocessing temp dirs left by killed workers"),
    # ASK-7790: a day in the daily run. It was a day under low disk too, because a
    # running suite may still read its fixtures. Six hours without one write is 12
    # times the longest build bound and a held folder is kept by the census, while
    # the day-long wait kept 2.3 GB of idle folders standing on 2026-12-22.
    Rule("tmp-test-prefixes", ["{TMP}/T"], match=TEST_TEMP_RE, min_age_days=1,
         floor_min_age_days=LOW_DISK_IDLE_DAYS, gate=test_temp_gate, unlock=UNLOCK_NO_GIT,
         note="ASK-7790: temp folders of named tests; TEST_TEMP_PREFIXES names each creator"),
    # ASK-7790: what OpenCode builds write to their own temp folder: run logs, notes,
    # __pycache__, merged trees; 80,914 idle files, 1.7 GB on 2026-12-22. One top-level
    # entry at a time, never file by file: deleting the old files of a tree a build is
    # using leaves it a tree with holes. T/opencode itself is the parent, never a target.
    Rule("opencode-tmp", ["{TMP}/T/opencode"], kind="any", min_age_days=OPENCODE_TMP_DAYS,
         floor_min_age_days=LOW_DISK_IDLE_DAYS, gate=opencode_tmp_gate, unlock=UNLOCK_NO_GIT,
         proven=PROVEN_IF_GIT, note="ASK-7790: scratch of finished OpenCode builds"),
    # Printed command output: OpenCode reads it again within a minute, and after
    # that it is a big file nobody took up in 31 measured reads.
    Rule("opencode-tool-output", ["{HOME}/.local/share/opencode/tool-output"],
         kind="file", match=r"^tool_[A-Za-z0-9]+$", min_age_days=1.0 / 24,
         gate=tool_output_gate, note="ASK-7790: OpenCode's printed command output"),
    # ASK-7790 (2026-12-22): /private/tmp held 5.8 GB of idle ticket folders and
    # 0.8 GB of pytest runs that no rule looked at. These rules delete only what
    # the proof found recoverable; unreadable stays unreadable.
    # {TMP}/T too: ten folders of one ticket, 5 GB, idle since 2026-12-27, stood in the
    # per-user temp folder while the disk fell to 5 GB on 2026-12-29 (ASK-3829).
    Rule("systmp-ticket-scratch", ["{SYSTMP}", "{TMP}/T"], kind="dir",
         match=OLD_SCRATCH_RE, min_age_days=OPENCODE_TMP_DAYS,
         floor_min_age_days=LOW_DISK_IDLE_DAYS, gate=old_scratch_gate,
         proven=True, unlock=UNLOCK_FOR_PROOF,
         note="ASK-7790, ASK-3829: idle scratch of tickets, reviews and tests; proof saves the rest"),
    # The builders' second folder, on the ticket rule's terms whatever the name: 188 of its 280
    # entries had no ticket in theirs. Documents of our own lie there too, so all is proven and
    # saved. Folders only: a file has no proof, and 225 of them were 4 MB (ASK-7562, PR 1692).
    Rule("systmp-opencode", ["{SYSTMP}/opencode"], kind="dir", min_age_days=OPENCODE_TMP_DAYS,
         floor_min_age_days=LOW_DISK_IDLE_DAYS, gate=new_copy_gate, proven=True,
         note="ASK-7562: idle folders of builds; proof saves what no remote holds"),
    # clock: three run folders, 480 MB, held test files dated years ahead and stayed "young".
    Rule("systmp-pytest", ["{SYSTMP}/pytest-of-*", "{TMP}/T/pytest-of-*",
                           "{TMP}/T/pytest-of-gate-*/pytest-of-*"], kind="dir",
         match=r"^pytest-[0-9]+$", min_age_days=PYTEST_IDLE_HOURS / 24,
         clock=pytest_last_change, gate=pytest_run_gate, proven=True,
         note="ASK-7790: idle pytest runs under /private/tmp and the user temp folder"),
    # clock: with newest_mtime one file dated in the future made a folder "young" for good.
    Rule("scratch-released", ["{CLAUDETMP}/*/*/scratchpad"], min_age_days=0,
         clock=last_change, gate=released_scratch_gate, proven=True, unlock=UNLOCK_FOR_PROOF,
         note="ASK-7790: a scratchpad folder marked .scratch-released, or idle for 3 hours"),

    # tmp-verify-staged is gone (ASK-7790). It took a tmp.X with a linked worktree at wt/
    # after an hour and read nothing else in it, so a repo or unsaved files beside wt/
    # went unsaved. tmp-mktemp-shell matches the same folders and has the proof.
    # pr-review-agent.sh removes its own run./ctx. dir in an EXIT trap; what is
    # left is from a killed run. Nothing reads these after the run (read the
    # script's review_scratch_cleanup). Hand-made dirs (sana*, pr334*) do not match.
    Rule("review-scratch-runs", ["{HOME}/.config/kipi/review-scratch"], match=r"^(run|ctx)\.[A-Za-z0-9]+$",
         min_age_days=1, unlock=True, note="ASK-4234: orphaned review run and PR-context dirs"),
    # ASK-7562 (2026-12-24): no git at any depth means no commit to lose, and a
    # secret file still keeps it. 6 h daily, 3 h under low disk. Only an empty
    # folder or a measured NO_GIT_SHAPES layout passes; no commit speaks for the
    # rest, so they stay for tmp-mktemp-shell, unchanged.
    Rule("tmp-no-git", ["{TMP}/T"], match=r"^tmp\.[A-Za-z0-9]{6,}$",
         min_age_days=LOW_DISK_IDLE_DAYS, floor_min_age_days=SCRATCH_IDLE_HOURS / 24,
         gate=no_git_gate, clock=newest_written_or_ctime,
         note="ASK-7562: empty or a NO_GIT_SHAPES tmp.X with no git or secret; 6 h daily, 3 h under low disk"),
    # ASK-5443: gate + wt_child. The gate keeps a parked checkout git cannot vouch for;
    # wt_child prunes the .git/worktrees entry of a clean wt/ it does delete.
    Rule("tmp-mktemp-shell", ["{TMP}/T"], match=r"^tmp\.[A-Za-z0-9]{6,}$", min_age_days=7,
         floor_min_age_days=LOW_DISK_IDLE_DAYS, gate=mktemp_shell_gate,
         floor_gate=holds_git_gate, wt_child="wt", unlock=UNLOCK_NO_GIT, proven=PROVEN_IF_GIT,
         note="shell mktemp -d dirs; 7 days because agent jobs park worktrees here, so "
              "the low-disk run (6 h, ASK-7790) keeps any with a .git at any depth"),
    # ASK-3976. The old rule targeted the PARENT folder with an open-files gate. The
    # parent always holds the live clone, so it skipped every day from 2026-09-29.
    # Each clone is a child now, and lsof cannot gate it: every clone's main binary
    # is a hardlink of the app's, so every clone shows one open file. Birth time
    # against running main processes is the liveness signal (clone_live_gate).
    Rule("chrome-code-sign-clone", ["{TMP}/X/*.code_sign_clone"], match=r"^code_sign_clone\.[A-Za-z0-9]+$",
         min_age_days=1.0 / 24, gate=clone_live_gate, shared_probe=clone_shares_app_blocks,
         note="ASK-3976: bundle clones leaked by killed browser launches; ~0 bytes until an app update"),
    Rule("review-trees", ["{HOME}/.config/kipi/review-trees"], min_age_days=14, git_gate=True,
         note="detached-HEAD checkouts made by the PR review agent"),
    Rule("review-trees-finished", ["{HOME}/.config/kipi/review-trees"],
         match=REVIEW_TREE_RE.pattern, min_age_days=0, git_gate=True, gate=finished_pr_gate,
         note="ASK-4228: trees of merged or closed PRs at any age"),
    Rule("review-tree-locks", ["{HOME}/.config/kipi/review-trees"], kind="file",
         match=r"\.lock$", min_age_days=14),
    # ignored_dirty: review trees are left out on purpose. pr-review-agent.sh makes
    # them and nobody works in them, and their test residue (.lock files) would make
    # review-trees-finished keep every tree forever.
    Rule("kipi-worktrees", ["{HOME}/.config/kipi/worktrees"], min_age_days=21, git_gate=True,
         ignored_dirty=True,
         note="Sana's issue worktrees; 21 days + clean, unfinished work is never touched"),
    Rule("agent-worktrees",
         ["{HOME}/projects/*/.claude/worktrees", "{HOME}/projects/*/projects/*/.claude/worktrees"],
         match=r"^agent-", min_age_days=7, git_gate=True, ignored_dirty=True,
         note="Claude Code EnterWorktree leftovers"),
    Rule("projects-wt", ["{HOME}/projects/_wt"], min_age_days=21, git_gate=True, ignored_dirty=True),
    Rule("sana-work", ["{HOME}/.cache/sana-work"], min_age_days=14, git_gate=True, ignored_dirty=True),
    Rule("codex-sessions", ["{HOME}/.codex/sessions"], kind="file", recursive=True, min_age_days=30),
    # ASK-7562 (measured 2026-12-24 4:42 PM): Codex marketplace updates left 66
    # .staging/marketplace-upgrade-XXXXXX folders (1.86 GB, up to 206 h old) and 10
    # marketplace-backup-XXXXXX folders (0.85 GB); 70 folders, 2.16 GB, were over 6 h.
    # Only these names directly in these two parents. The live marketplaces, locks,
    # plugins and auth/config files keep their names and their place.
    Rule("codex-marketplace-work",
         ["{HOME}/.codex/.tmp/marketplaces/.staging", "{HOME}/.codex/.tmp/marketplaces"],
         kind="dir", match=r"^(?:marketplace-upgrade|marketplace-backup)-[A-Za-z0-9]{6}$",
         min_age_days=6.0 / 24, floor_min_age_days=3.0 / 24,
         clock=newest_written_or_ctime, open_files_gate=True, gate=codex_marketplace_work_gate,
         note="ASK-7562: Codex update work folders; 6 h daily, 3 h under low disk"),
    # Age 0 (ASK-4228): the 7-day gate kept 1.5 GB of downloads the founder then
    # deleted by hand at 100% disk. An app re-downloads its update; a cache an
    # updater has open is still caught by the live gate.
    Rule("updater-caches", ["{HOME}/Library/Caches"], match=r"(ShipIt$|-updater$|^@.*updater$)",
         min_age_days=0, note="Squirrel/ShipIt and electron-updater keep every downloaded app update"),
    Rule("claude-mcp-logs", ["{HOME}/Library/Caches/claude-cli-nodejs/*/mcp-logs-*"], kind="file",
         match=r"\.jsonl$", min_age_days=1,
         note="ASK-4228: Claude Code MCP debug logs; 27,634 files, 1.0 GB on 2026-11-09"),
    # REPORT-ONLY (ASK-4228): on 2026-11-09 the founder chose not to delete one
    # such folder, a consulting/Cookie session's 5.4 GB scratch, because that
    # session's work might not be finished. So this class logs what it would free
    # and deletes nothing until "session_scratch_apply": true in disk-janitor.json.
    Rule("claude-session-scratch", ["{CLAUDETMP}/*/*"], match=r"^scratchpad$", min_age_days=0.25,
         parent_match=SESSION_PARENT_RE, gate=session_ended_gate, apply_switch="session_scratch_apply",
         proven=True, unlock=UNLOCK_FOR_PROOF,
         note="ASK-4228: scratch of ended Claude sessions; 7.8 GB on 2026-11-09"),

    Rule("docker-install-leftover", ["{HOME}/Library/Application Support/com.docker.install"],
         match=r"^in_progress$", min_age_days=1),
    Rule("npx-cache", ["{HOME}/.npm/_npx"], min_age_days=30),
    # ASK-7790: age 0, the archive is the gate. The reaper archives an orphan
    # only once it reads it, and the live gate still keeps a tree a process holds.
    Rule("reaper-orphans", ["{HOME}/.config/kipi/review-trees", "{HOME}/.config/kipi/worktrees",
                            "{CLAUDETMP}/*/*", "{CLAUDETMP}/*/*/scratchpad", "{SYSTMP}"],
         min_age_days=0, gate=orphan_archived_gate, listed=orphan_manifest_trees,
         proven=True, archived=orphan_archived_ids,
         note="ASK-7790: trees git has lost, archived and recorded by worktree-reaper.py"),
]


# ----------------------------------------------------------------------------
# context

def _now():
    return float(os.environ.get("JANITOR_NOW") or time.time())


def _home():
    return os.path.realpath(os.environ.get("JANITOR_HOME") or os.path.expanduser("~"))


def _claude_tmp():
    return os.path.realpath(os.environ.get("JANITOR_CLAUDETMP") or "/tmp/claude-%d" % os.getuid())


def _kipi_dir(home):
    return os.path.join(home, ".config", "kipi")


def _log_path(home):
    return os.environ.get("JANITOR_LOG") or os.path.join(_kipi_dir(home), "disk-janitor.log")


def _looked_at_path(ctx):
    """The last-run file next to ctx.log_path, named for this kind of run: the daily
    list has to outlive the 5-minute check (trigger floor or released)."""
    kind = ctx.mode
    if kind == "apply" and ctx.trigger != "run":
        kind = ctx.trigger
    elif kind == "apply" and getattr(ctx, "saves_only", False):
        kind = "saves"
    name = os.path.basename(ctx.log_path)
    if name.endswith(".log"):
        name = name[:-len(".log")]
    return os.path.join(os.path.dirname(ctx.log_path),
                        "%s-last-%s.log" % (name, kind))


def _path_key(path):
    """The one casefolded real path used for liveness comparisons on macOS."""
    return os.path.realpath(path).casefold()


# Stable proof API used by worktree-reaper.py (it loads this file by path):
#   Proof
#   Kept
#   is_secret
#   entries
#   content_id
#   held_objects
#   prove
#   prove_named
#   save_dir
#   save_proven
#   check_unchanged
#   delete_proven
# These names take only Proof and never depend on Rule, ctx.bump, ctx._sessions
# or any other Ctx-only attribute.
def _noop_log(rule, path, action, nbytes=0, reason="", tag="", **more):
    pass


class Proof(object):
    """The small context the proof API takes.

    home defaults to _home(). fleet_repos and held_ids are per-run caches.
    salvage_store is None or (module with _salvage_target, its cfg). log is a
    callable with Ctx.log's signature; None means do nothing.

    With own_tree=True the proof answers for the files on disk only. It does not
    answer for the index, for a detached HEAD commit, or for what the tree's own
    git dir holds (reflog, rebase state). The caller saves those to a ref and a
    bundle first.
    """

    def __init__(self, home=None, log=None, salvage_store=None):
        self.home = _home() if home is None else home
        self.fleet_repos = None
        self.held_ids = None
        self.salvage_store = salvage_store
        self.kept_git = []
        self.kept_documents = []
        self.unsaved = []
        self.store_down = None      # why no save can be written in this run
        self.store_waiting = 0
        self.store_works = False    # a save was written in this run
        self.save_origin_views = None
        self.save_origin_ids = None
        self.save_sources = None
        self.saves = {}
        self.log = _noop_log if log is None else log


class Ctx(Proof):
    def __init__(self, mode, rules, trigger="run"):
        self.mode = mode                                    # "dry" | "apply"
        self.rules = rules
        self.trigger = trigger                              # "run" | "floor"
        self.now = _now()
        self.began_ns = time.time_ns()      # the disk's own clock, never JANITOR_NOW
        super(Ctx, self).__init__(_home(), log=self.log)
        self.tmp = os.path.realpath(os.environ.get("JANITOR_TMPBASE") or _darwin_tmp_base())
        self.claudetmp = _claude_tmp()
        # ASK-7790: /private/tmp. reaper-orphans deletes only a folder the reaper
        # has archived and recorded; the two systmp rules carry their own gates.
        self.systmp = os.path.realpath(os.environ.get("JANITOR_SYSTMP") or "/private/tmp")
        self.roots = [self.home, self.tmp, self.claudetmp, self.systmp]
        # /private/tmp may itself be a parent: reaper-orphans and
        # systmp-ticket-scratch list its direct children. Every other parent
        # sits under a root.
        self.parent_roots = {self.systmp}
        self.log_path = _log_path(self.home)
        self.run_id = uuid.uuid4().hex[:8]
        self._looked_at_written = False
        self.config, self.config_path = load_config(self.home)
        self._use_census(*_live_census())
        self.newest = 0.0       # the last change of the target, at the first look
        self.opened = {}        # file this run made readable -> (its ctime after, before), ns
        self._sessions = False  # not computed yet; None = unknown
        self._short_live_ids = None
        self.session_err = ""
        self.pr_cache = {}
        self._procs = False     # not read yet; None = unknown
        self.bundle_cache = {}
        self.apps_dir = os.environ.get("JANITOR_APPS") or "/Applications"
        self.shared_bytes = {}  # rule -> du bytes of targets whose blocks a clone source still holds
        self.counts = {}        # rule -> {action -> n}
        self.bytes = {}         # rule -> bytes that were / would be deleted
        self.report_bytes = {}  # rule -> bytes a report-only rule would free
        self.errors = 0
        self.failed = {}        # path -> reason, each delete that failed in this run
        self.prune_repos = set()
        self.targets = []       # (rule, path, bytes) planned or deleted

    def bump(self, rule, action, nbytes=0):
        c = self.counts.setdefault(rule, {})
        c[action] = c.get(action, 0) + 1
        if action == "delete":
            self.bytes[rule] = self.bytes.get(rule, 0) + nbytes
        if action == "report":
            self.report_bytes[rule] = self.report_bytes.get(rule, 0) + nbytes

    def fail(self, rule, path, reason):
        self.errors += 1
        self.failed[path] = "%s: %s" % (rule, reason)

    def _use_census(self, live, ok):
        self.live, self.live_ok = live, ok
        self.census_at = time.monotonic()
        # One set lookup per candidate instead of a scan of the census: the
        # MCP-log rule alone has ~43k candidates and the census ~16k paths.
        self.live_set = set(_path_key(p) for p in self.live)
        self.live_ancestors = set()
        for held in self.live:
            d = os.path.dirname(_path_key(held))
            while d and d not in self.live_ancestors and d != os.path.dirname(d):
                self.live_ancestors.add(d)
                d = os.path.dirname(d)

    def live_holder(self, real):
        """The path in real that a process has open or works in, or None.

        A census says "in use" for CENSUS_FRESH_S; after that it is taken again before it
        keeps a folder. The run of 4:15 PM on 2026-12-23 kept 20 GB at 4:22 for a process
        that had gone (ASK-7790). One that fails keeps the folder."""
        if not self.is_live(real):
            return None
        if time.monotonic() - self.census_at >= CENSUS_FRESH_S:
            live, ok = _live_census()
            if ok:
                self._use_census(live, ok)
                if not self.is_live(real):
                    return None
        key = _path_key(real)
        return next((p for p in self.live if (p.casefold() + os.sep).startswith(key + os.sep)), real)

    def is_live(self, real):
        """The census rule from before ASK-4228, as set lookups: held == real, or
        held is under real. macOS keeps the spelling from the caller, so both
        sides are casefolded."""
        key = _path_key(real)
        return key in self.live_set or key in self.live_ancestors

    def switch_on(self, name):
        return self.config.get(name) is True

    def session_liveness(self):
        """(live session ids, haystack of process command lines + open paths), or
        None when any source cannot be read."""
        if self._sessions is False:
            self._sessions = self._read_sessions()
        return self._sessions

    def _read_sessions(self):
        if not self.live_ok:
            self.session_err = "the lsof census failed"
            return None
        reg = os.path.join(self.home, ".claude", "sessions")
        try:
            names = sorted(os.listdir(reg))
        except OSError as e:
            self.session_err = "no session registry at %s (%s)" % (reg, e.strerror)
            return None
        ids = set()
        for name in names:
            if not name.endswith(".json"):
                continue
            stem = name[:-len(".json")]
            try:
                with open(os.path.join(reg, name)) as fh:
                    rec = json.load(fh)
                pid = int(rec["pid"])
                sid = str(rec["sessionId"])
            except (OSError, ValueError, KeyError, TypeError):
                # A record we cannot read could name any session; if its pid is
                # alive, nothing in this run can be called ended.
                if stem.isdigit() and _pid_alive(int(stem)):
                    self.session_err = "unreadable registry record %s for a live pid" % name
                    return None
                continue
            if _pid_alive(pid):
                ids.add(sid)
        try:
            r = subprocess.run(["ps", "-axww", "-o", "command="], capture_output=True,
                               text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.session_err = "ps failed (%s)" % e
            return None
        if r.returncode != 0 or not r.stdout.strip():
            self.session_err = "ps failed (exit %d)" % r.returncode
            return None
        return ids, r.stdout + "\n" + "\n".join(self.live)

    def processes(self):
        """[(start epoch, executable path)] for every process, or None if ps
        cannot be read. JANITOR_PROCS (JSON list of {start, exe}, or null) is the
        test seam."""
        if self._procs is False:
            self._procs = self._read_procs()
        return self._procs

    def _read_procs(self):
        raw = os.environ.get("JANITOR_PROCS")
        if raw is not None:
            data = json.loads(raw)
            return None if data is None else [(float(p["start"]), p["exe"]) for p in data]
        try:
            r = subprocess.run(["ps", "-axww", "-o", "lstart=,comm="], capture_output=True,
                               text=True, timeout=60, env=dict(os.environ, LC_ALL="C", LANG="C"))
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode != 0 or not r.stdout.strip():
            return None
        return parse_ps_lstart(r.stdout)

    def pr_state(self, slug, n):
        """MERGED / CLOSED / OPEN from gh, or "" for any failure. One call per PR."""
        key = (slug, n)
        if key in self.pr_cache:
            return self.pr_cache[key]
        gh = (os.environ.get("JANITOR_GH") or shutil.which("gh")
              or shutil.which("gh", path="/opt/homebrew/bin:/usr/local/bin"))
        state = ""
        if gh:
            try:
                r = subprocess.run([gh, "pr", "view", n, "-R", slug, "--json", "state", "-q", ".state"],
                                   capture_output=True, text=True, timeout=30)
                state = r.stdout.strip() if r.returncode == 0 else ""
            except (OSError, subprocess.TimeoutExpired):
                state = ""
        self.pr_cache[key] = state
        return state

    def log(self, rule, path, action, nbytes=0, reason="", tag="", **more):
        rec = {"ts": _iso(time.time()), "run": self.run_id, "mode": self.mode,
               "rule": rule, "path": path, "action": action, "bytes": nbytes}
        if reason:
            rec["reason"] = reason
        if tag:
            rec["tag"] = tag
        rec.update(more)
        if action in ("skip", "would-delete", "kept", "would-drop"):
            mode = "a" if self._looked_at_written else "w"
            _append_json(_looked_at_path(self), rec, mode)
            self._looked_at_written = True
        else:
            _append_json(self.log_path, rec)


def parse_ps_lstart(text):
    """`ps -axww -o lstart=,comm=` under LC_ALL=C -> [(start epoch, comm)], or None
    when any line's date does not parse (then the table is unknown, never partial).
    Pinned against captured output by test_disk_janitor_reclaim.PsParser."""
    out = []
    for line in text.splitlines():
        parts = line.split(None, 5)
        if len(parts) < 6:
            continue
        try:
            start = time.mktime(time.strptime(" ".join(parts[:5]), "%a %b %d %H:%M:%S %Y"))
        except ValueError:
            return None
        out.append((start, parts[5]))
    return out


def _darwin_tmp_base():
    # $TMPDIR is /var/folders/xx/yyy/T/ ; the base (T, C, X siblings) is its parent.
    # launchd jobs have no TMPDIR, so ask confstr, which is what the shell does.
    t = os.environ.get("TMPDIR")
    if not t:
        try:
            t = os.confstr("CS_DARWIN_USER_TEMP_DIR")
        except (ValueError, AttributeError):
            t = None
    if not t:
        return "/nonexistent-tmp-base"
    return os.path.dirname(os.path.realpath(t.rstrip("/")))


def _live_census():
    """Every path any live process holds: cwd, text, mmap, open fds. One lsof
    call for the whole run. A failure here returns an empty census, which the
    age gates still bound; it does not turn the run off. It does mark the census
    not-ok, and the session-scratch class (no real age gate) then keeps all."""
    raw = os.environ.get("JANITOR_LIVE")
    if raw is not None:
        data = json.loads(raw)
        if data is None:        # test seam: a census that failed
            return [], False
        return sorted(set(os.path.realpath(p) for p in data)), True
    try:
        out = subprocess.run(["lsof", "-n", "-Fn"], capture_output=True,
                             text=True, timeout=180).stdout
    except (OSError, subprocess.TimeoutExpired):
        return [], False
    paths = set()
    for line in out.splitlines():
        if line.startswith("n/"):
            paths.add(os.path.realpath(line[1:]))
    return sorted(paths), bool(paths)


def _pid_alive(pid):
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True     # exists, owned by someone else
    except OSError:
        return True     # cannot tell -> treat as live
    return True


def _wrote_the_lock(pid, written):
    """True when pid lives and can be the process that wrote a lock at `written`.

    A number alone kept a killed run for good (PR 1713 review): a dead child that nobody
    collected still has one, and a later process can get it again. What ps cannot tell
    counts as living."""
    if not _pid_alive(pid):
        return False
    try:
        # In UTC: local time has one hour a year twice, and an hour of slack for it let a
        # number that was reused within that hour keep the run (PR 1713 review).
        r = subprocess.run(["ps", "-p", str(pid), "-o", "stat=", "-o", "lstart="],
                           capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, LC_ALL="C", LANG="C", TZ="UTC"))
        state, _, born = r.stdout.strip().partition(" ")
        if state.startswith("Z"):
            return False
        # ps counts whole seconds, and Linux derives them from the boot time.
        return calendar.timegm(time.strptime(born.strip(), "%a %b %d %H:%M:%S %Y")) <= written + 2
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return True


def load_config(home):
    """disk-janitor.json. Missing or broken means every switch is off."""
    path = os.path.join(_kipi_dir(home), "disk-janitor.json")
    try:
        with open(path) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}, path
    return (data if isinstance(data, dict) else {}), path


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(t))


def _open_log(path, mode):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    return open(path, mode)


def _append_json(path, rec, mode="a"):
    with _open_log(path, mode) as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")


def _reset_log(path):
    with _open_log(path, "w"):
        pass


# ----------------------------------------------------------------------------
# measurement

def newest_mtime(path):
    """Newest mtime in the tree, symlinks not followed. A file: its own mtime."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0.0
    newest = st.st_mtime
    if not os.path.isdir(path) or os.path.islink(path):
        return newest
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            try:
                m = os.lstat(os.path.join(root, name)).st_mtime
            except OSError:
                continue
            if m > newest:
                newest = m
    return newest


def tree_bytes(path):
    """Allocated bytes. APFS clones share blocks, so this can overstate what a
    delete frees; df before/after is the number that counts."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if not os.path.isdir(path) or os.path.islink(path):
        return st.st_blocks * 512
    total = 0
    linked = {}
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in files:
            full = os.path.join(root, name)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            value = st.st_blocks * 512
            if _set_aside(linked, st, value):
                continue
            total += value
    return total + sum(_all_names_here(linked))


IGNORED_REGENERABLE = re.compile(r"(^|/)(__pycache__/|\.pytest_cache/|[^/]*\.pyc$)")


def git_state(path, ignored=False):
    """'clean' | 'dirty' | 'error' | 'not-a-repo' | 'unreadable'. ignored=True counts
    any ignored path as dirty except Python byte-code caches, which only the
    interpreter writes and which every worker tree that ran a test holds."""
    # PR 841 round 4: a mode-000 target hid its .git, read as not-a-repo, passed the
    # gate and then failed rmtree on every run, paging each time.
    if not os.access(path, os.R_OK | os.X_OK):
        return "unreadable"
    # lexists, finding 2: a dangling .git symlink is not "no repo"; git then errors.
    if not os.path.lexists(os.path.join(path, ".git")):
        return "not-a-repo"
    # Without the option git writes the index back, and .git gets a new date. Each run then made
    # every folder it had only looked at young again: 2,532 of 2,937 on 2026-12-24 (ASK-7444).
    cmd = ["git", "--no-optional-locks", "-C", path, "status", "--porcelain", "--untracked-files=normal"]
    if ignored:
        cmd.append("--ignored=matching")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return "error"
    # PR 841 round 4, major: with a mode-000 subdir git exits 0, prints nothing on
    # stdout and says "Permission denied" on stderr. Reading that as clean let
    # rmtree destroy every readable file of a worktree holding unsaved work. Any
    # stderr means git did not see the whole tree, so it is not "clean".
    if r.returncode != 0 or r.stderr.strip():
        return "error"
    for line in r.stdout.splitlines():
        if not line.strip():
            continue
        if line.startswith("!! ") and IGNORED_REGENERABLE.search(line[3:].strip('"')):
            continue
        return "dirty"
    return "clean"


def parent_repo_of_worktree(path):
    """A linked worktree's .git is a FILE: 'gitdir: <repo>/.git/worktrees/<name>'."""
    dotgit = os.path.join(path, ".git")
    if not os.path.isfile(dotgit):
        return None
    try:
        with open(dotgit) as fh:
            line = fh.read().strip()
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    gitdir = line[len("gitdir:"):].strip()
    marker = os.sep + ".git" + os.sep + "worktrees" + os.sep
    idx = gitdir.find(marker)
    if idx < 0:
        return None
    return gitdir[:idx]


def open_files_problem(path):
    """Why this folder must stay, or None when lsof clearly finds it free.

    lsof +D exits 0 when it finds a holder and 1 when it finds none. Either is
    an answer only with empty stderr. Any other exit, a warning, or a timeout
    cannot prove the folder free, so it stays. No -w: it hides "can't opendir", and a
    folder lsof could not look into read as free (PR 1745 review). On this Mac lsof said
    nothing on stderr for eight real folders, so plain warnings hold nothing for good.
    """
    if os.environ.get("JANITOR_NO_OPENFILES") == "1":
        return None
    try:
        r = subprocess.run(["lsof", "+D", path], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as err:
        return "lsof +D could not answer: %s" % err
    if r.returncode not in (0, 1) or r.stderr.strip():
        return "lsof +D could not answer (exit %d): %s" % (
            r.returncode, r.stderr.strip() or "no error text")
    return "open files" if r.stdout.strip() else None


def has_open_files(path):
    """True when the folder is open, or lsof cannot clearly say it is free."""
    return open_files_problem(path) is not None


# ----------------------------------------------------------------------------
# the decision, one target at a time

def inside_roots(ctx, path):
    real = os.path.realpath(path)
    for root in ctx.roots:
        if real == root:
            return False
        if real.startswith(root + os.sep):
            return True
    return False


def consider(ctx, rule, parent, path):
    """Decide one candidate. Returns the action taken/planned."""
    name = os.path.basename(path)
    if not rule.match.search(name):
        return "nomatch"
    if os.path.islink(path):
        ctx.bump(rule.name, "skip-symlink")
        ctx.log(rule.name, path, "skip", reason="symlink")
        return "skip"
    # Allowlist: direct child of the rule's parent, and under a root. A glob
    # that resolved somewhere surprising is refused here, not deleted.
    if os.path.realpath(os.path.dirname(path)) != os.path.realpath(parent) and not rule.recursive:
        ctx.bump(rule.name, "refuse")
        ctx.log(rule.name, path, "refuse", reason="not a direct child of the rule parent")
        return "refuse"
    if not inside_roots(ctx, path) or not (inside_roots(ctx, parent)
                                           or os.path.realpath(parent) in ctx.parent_roots):
        ctx.bump(rule.name, "refuse")
        ctx.log(rule.name, path, "refuse", reason="outside HOME and the temp base")
        return "refuse"
    is_dir = os.path.isdir(path)
    if rule.kind == "dir" and not is_dir:
        return "nomatch"
    if rule.kind == "file" and is_dir:
        return "nomatch"
    if rule.gate is session_ended_gate:
        # Before the walk for its age: an open session has the largest scratchpads.
        verdict = rule.gate(ctx, path)
        if verdict is not None:
            ctx.bump(rule.name, verdict[0])
            ctx.log(rule.name, path, "skip", reason=verdict[1])
            return "skip"
    ctx.newest = rule.clock(ctx, path) if rule.clock else newest_mtime(path)
    age_days = (ctx.now - ctx.newest) / DAY
    ctx.age_hours = age_days * 24
    min_age = rule.min_age_days
    if ctx.trigger == "floor" and rule.floor_min_age_days is not None:
        min_age = rule.floor_min_age_days
    if age_days < min_age:
        ctx.bump(rule.name, "skip-young")
        if rule.proven is True:
            # Seven marked folders left no line on 2026-12-23, and nobody could see why.
            # Only the scratch rules: every rule would add 7,000 lines a run.
            ctx.log(rule.name, path, "skip", tag="skip-young",
                    reason="last change %.1fh before this run began, the rule asks for %.1fh"
                    % (age_days * 24, min_age * 24))
        return "skip"
    real = os.path.realpath(path)
    holder = ctx.live_holder(real)
    if holder is not None:
        ctx.bump(rule.name, "skip-live")
        ctx.log(rule.name, path, "skip", reason="held by a live process: %s" % holder)
        return "skip"
    if rule.git_gate and is_dir:
        state = git_state(path, ignored=rule.ignored_dirty)
        if state == "not-a-repo":
            # PR 849 review, finding 2 (major): not-a-repo used to fall through as
            # clean, so every git-gated rule deleted any aged folder with no .git.
            # No rule here needs to remove a plain folder, so none opts out.
            ctx.bump(rule.name, "skip-not-a-repo")
            ctx.log(rule.name, path, "skip", reason="git-gated rule and no .git: not a checkout")
            return "skip"
        if state == "dirty":
            ctx.bump(rule.name, "skip-dirty")
            ctx.log(rule.name, path, "skip", reason="dirty git checkout")
            return "skip"
        if state == "error":
            ctx.bump(rule.name, "skip-git-error")
            ctx.log(rule.name, path, "skip", reason="git status failed or could not read the whole tree")
            return "skip"
        if state == "unreadable":
            # A skip, not a delete error: an error re-pages every run and the
            # janitor can never fix it (round 4, finding 2).
            ctx.bump(rule.name, "skip-unreadable")
            ctx.log(rule.name, path, "skip", reason="target is not readable; the git gate cannot see inside")
            return "skip"
    if rule.open_files_gate:
        problem = open_files_problem(path)
        if problem is not None:
            ctx.bump(rule.name, "skip-open-files")
            ctx.log(rule.name, path, "skip", reason=problem)
            return "skip"
    for gate in (rule.gate, rule.floor_gate if ctx.trigger == "floor" else None):
        verdict = gate(ctx, path) if gate is not None else None
        if verdict is not None:
            if verdict[0] == "skip-documents":
                ctx.kept_documents.append("%s: %s" % (path, verdict[1]))
            ctx.bump(rule.name, verdict[0])
            ctx.log(rule.name, path, "skip", reason=verdict[1])
            return "skip"
    if is_dir and rule.unlock == UNLOCK_NO_GIT:
        after_open = no_git_documents_gate if rule.gate is mktemp_shell_gate else None
        verdict = unlock_unless_git(ctx, path, min_age, after_open=after_open)
        if verdict is not None:
            if verdict[0] == "skip-git":
                ctx.kept_git.append("%s: %s" % (path, verdict[1]))
            if verdict[0] == "skip-documents":
                ctx.kept_documents.append("%s: %s" % (path, verdict[1]))
            ctx.bump(rule.name, verdict[0])
            ctx.log(rule.name, path, "skip", reason=verdict[1])
            return "skip"
    if rule.unlock == UNLOCK_FOR_PROOF and ctx.mode == "apply" and _open_for_owner(ctx, path):
        # What was shut has an age and may hold a marker. The next pass finds nothing shut.
        return consider(ctx, rule, parent, path)
    seen, save, names, save_bytes, no_save = None, {}, {}, 0, []
    # Asked after the unlock, so a repo in a folder that was shut is seen.
    prove_it = rule.proven
    if prove_it == PROVEN_IF_GIT:
        prove_it = is_dir and git_place(path) is not None
    if prove_it:
        try:
            archived = rule.archived(ctx, path) if getattr(rule, "archived", None) else ()
            own_tree = ONE_DOWN if rule.wt_child else False
            made = None if getattr(rule, "archived", None) else pytest_made(path)
            no_save = no_save_parts(ctx, rule, path)
            git_packs = (rule.name in ("scratch-released", "claude-session-scratch",
                                       "systmp-ticket-scratch", "systmp-opencode", "systmp-pytest")
                         and getattr(rule, "archived", None) is None)
            prove_kw = dict(own_tree=own_tree, archived=archived or (), made=made, no_save=no_save)
            if git_packs:
                prove_kw["git_packs"] = True
            seen, save, names = prove_named(ctx, path, **prove_kw)
        except Kept as kept:
            _log_kept(ctx, rule, path, kept)
            # Not for the PROVEN_IF_GIT rules, which prove nothing in a part without git, nor
            # for an archived tree, whose record names the whole tree.
            if kept.tag == "skip-secret" and rule.proven is True and rule.archived is None:
                take_parts(ctx, rule, path)
            return "skip"
        save_bytes = sum(seen[rel].st_size for rel in save)
    # Real disk, never du: every number the janitor gives is one that df can confirm.
    nbytes = freed_bytes(path, seen) if is_dir else tree_bytes(path)
    if prove_it:
        try:
            git_limit = check_save_pays(ctx, path, seen, save, nbytes,
                                        and_git="git-pack" in names.values())
        except Kept as kept:
            _log_kept(ctx, rule, path, kept)
            return "skip"
    made_count = sum(1 for value in names.values() if value == "test-made")
    package_count = sum(1 for value in names.values() if value == "package")
    git_pack_count = sum(1 for value in names.values() if value == "git-pack")
    unfinished_push_count = sum(1 for value in names.values() if value == "unfinished-push")
    unsaved = sum(1 for value in names.values() if value == "no-save")
    no_save_note = "; %d files not saved, on the word of the owner's marker: %s" % (
        unsaved, "; ".join(sorted(set(why for _, why in no_save)))) if unsaved else ""
    # The founder asked for a tracker of what can be cleaned (2026-11-18). A clone
    # that shares the app's blocks would show 1.5 GB each that no delete frees, so
    # its du bytes go to a separate "shared" bucket and count 0 toward freed.
    shared = bool(rule.shared_probe and is_dir and rule.shared_probe(ctx, path))
    if shared:
        nbytes_du = tree_bytes(path)
        ctx.shared_bytes[rule.name] = ctx.shared_bytes.get(rule.name, 0) + nbytes_du
        nbytes = 0
    repo = parent_repo_of_worktree(path) if is_dir and not prove_it else None
    if is_dir and rule.wt_child:
        repo = parent_repo_of_worktree(os.path.join(path, rule.wt_child))
    if rule.apply_switch and not ctx.switch_on(rule.apply_switch):
        ctx.bump(rule.name, "report", nbytes)
        # The floor job repeats hourly while under FLOOR_GB, and the same 165
        # report lines were 54 KB of an 83 KB run (2026-11-09) in a log with no
        # rotation. Its summary still carries the count and the bytes.
        if ctx.trigger != "floor":
            ctx.log(rule.name, path, "report", nbytes, reason="report-only: %s is not true in %s; %.1fh old" % (
                rule.apply_switch, ctx.config_path, age_days * 24))
        return "report"
    if ctx.mode != "apply":
        ctx.bump(rule.name, "delete", nbytes)
        ctx.targets.append((rule.name, path, nbytes))
        reason = "%.1fd old%s" % (
            age_days, "; shares the app's blocks, %.2f GB du, ~0 freed" % (nbytes_du / GB) if shared else "")
        if prove_it:
            reason += "; saves %d files (%.2f MB) first" % (
                len(save), save_bytes / (1024.0 * 1024.0))
        if made_count:
            reason += "; %d files in pytest run folders are not saved" % made_count
        if package_count:
            reason += "; %d files of published Python packages are not saved" % package_count
        if git_pack_count:
            reason += "; %d git packs are not saved whole, GitHub holds the rest" % git_pack_count
        if unfinished_push_count:
            reason += "; %d files of an unfinished git push are not saved" % unfinished_push_count
        ctx.log(rule.name, path, "would-delete", nbytes, reason=reason + no_save_note)
        return "would-delete"
    errors = []

    def onerror(fn, p, exc):
        errors.append("%s: %s" % (p, exc[1]))

    if is_dir and prove_it:
        try:
            save_and_delete(ctx, rule, path, seen, save, names, own_tree=own_tree,
                            git_limit=git_limit)
        except Kept as kept:
            _log_kept(ctx, rule, path, kept)
            return "skip"
        except OSError as e:
            ctx.fail(rule.name, path, str(e))
            ctx.bump(rule.name, "error")
            ctx.log(rule.name, path, "error", nbytes, reason=str(e)[:500])
            return "error"
    elif is_dir:
        if rule.unlock is True:
            _unlock_tree(path)
        log_contents(ctx, rule, path)
        shutil.rmtree(path, onerror=onerror)
    else:
        try:
            os.unlink(path)
        except OSError as e:
            errors.append("%s: %s" % (path, e))
    if errors:
        ctx.fail(rule.name, path, errors[0])
        ctx.bump(rule.name, "error")
        ctx.log(rule.name, path, "error", nbytes, reason="; ".join(errors)[:500])
        return "error"
    ctx.bump(rule.name, "delete", nbytes)
    ctx.targets.append((rule.name, path, nbytes))
    reason = "%.1fd old%s" % (
        age_days, "; shares the app's blocks, %.2f GB du, ~0 freed" % (nbytes_du / GB) if shared else "")
    if made_count:
        reason += "; %d files in pytest run folders are not saved" % made_count
    if package_count:
        reason += "; %d files of published Python packages are not saved" % package_count
    if git_pack_count:
        reason += "; %d git packs are not saved whole, GitHub holds the rest" % git_pack_count
    if unfinished_push_count:
        reason += "; %d files of an unfinished git push are not saved" % unfinished_push_count
    ctx.log(rule.name, path, "delete", nbytes, reason=reason + no_save_note)
    if repo:
        ctx.prune_repos.add(repo)
    return "delete"


def expand_parents(ctx, rule):
    import glob
    out = []
    for pat in rule.parents:
        pat = pat.replace("{HOME}", ctx.home).replace("{TMP}", ctx.tmp).replace(
            "{CLAUDETMP}", ctx.claudetmp).replace("{SYSTMP}", ctx.systmp)
        for p in sorted(glob.glob(pat)):
            if not os.path.isdir(p) or os.path.islink(p):
                continue
            if rule.parent_match and not rule.parent_match.search(os.path.basename(p)):
                continue
            out.append(p)
    return out


def _files_under(path):
    """{file: (inode, size, mtime)}. No ctime: a delete of a file renews it on the hard
    links that stay, and 27 files in one folder had their second name in another part.

    A link counts as itself, wherever os.walk lists it: with the folders while its target
    is there, with the files once it is gone. Our own delete of the target made a link look
    new, and a uv cache of 1.3 GB stayed for it (2026-12-23)."""
    found = {}
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            full = os.path.join(root, name)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                continue
            found[full] = (st.st_ino, st.st_size, st.st_mtime_ns)
    return found


def take_parts(ctx, rule, path):
    """path may go and stays only for a secret file in it: offer each folder in it alone.

    One .env in a test box kept 2.5 GB, and eight such folders 4 GB (ASK-7790, 2026-12-23).
    The secret file and the folders above it stay where they are, and nothing opens it.
    Each part goes through consider(), so it has its own age, live check, proof and save.

    Work anywhere in the whole folder since the run began keeps what is left of it. The first
    version looked only inside each part and took 10 of 10 from under a process that wrote
    beside them (review, 2026-12-23).

    released_scratch_gate is asked about every folder above too: a command that names one uses
    this part. session_ended_gate is asked only about the whole, whose path has the session's
    name. new_copy_gate and old_scratch_gate are asked only about the part: each delete renews
    the ctime above."""
    try:
        children = sorted(os.listdir(path))
    except OSError:
        return
    own = getattr(rule, "own_gate", rule.gate)
    above = getattr(rule, "above", []) + [path]
    before = getattr(rule, "before", None)
    if before is None:
        before = _files_under(path)
        # After the picture, so a write before it is seen here and a later one by the gate.
        late = _written_after(ctx, path, None, ctx.began_ns)
        if late is not None:
            _log_kept(ctx, rule, path, Kept("skip-changed", "%s was written during this run" % late))
            return

    def gate(ctx, sub):
        for full, now in _files_under(above[0]).items():
            if before.get(full) != now:
                return ("skip-changed", "%s was written during this run"
                        % os.path.relpath(full, above[0]))
        # The owner's word is for the whole folder. Two marked folders waited 3 hours more for
        # their parts, on a clock that this janitor's own deletes had started again (2026-12-23).
        if own is released_scratch_gate and _marked(ctx, above[0]) == (True, None):
            return kept_until(ctx, sub)
        asked = {released_scratch_gate: above + [sub], session_ended_gate: above[:1],
                 None: []}.get(own, [sub])
        return next((v for v in (own(ctx, folder) for folder in asked) if v is not None), None)

    part = copy.copy(rule)
    part.kind, part.match = "dir", re.compile("")
    part.own_gate, part.gate, part.above, part.before = own, gate, above, before
    for name in children:
        consider(ctx, part, path, os.path.join(path, name))


def needs_census(ctx, rule):
    """A rule whose age gate is under a day, or whose own gate reads liveness, leans
    on the lsof census to keep what a process is using. Finding 4: with lsof
    failed the census is empty, and only the session rule used to notice."""
    min_age = rule.min_age_days
    if ctx.trigger == "floor" and rule.floor_min_age_days is not None:
        min_age = rule.floor_min_age_days
    return min_age < 1.0 or rule.gate is not None


def run_rule(ctx, rule):
    if not ctx.live_ok and needs_census(ctx, rule):
        ctx.bump(rule.name, "skip-census-unknown")
        ctx.log(rule.name, "", "skip", reason="the lsof census failed and this rule needs it")
        return
    wanted = rule.listed(ctx) if rule.listed is not None else None
    parents = expand_parents(ctx, rule)
    if wanted is not None:
        # ASK-7790: an orphan can be anywhere, and the reaper's manifest says
        # where. Walk each recorded tree's parent too, not only the five
        # configured ones. consider() still refuses one outside the roots.
        seen = set(os.path.realpath(p) for p in parents)
        for tree in sorted(wanted):
            parent = os.path.dirname(tree)
            real = os.path.realpath(parent)
            if real in seen or not os.path.isdir(parent) or os.path.islink(parent):
                continue
            seen.add(real)
            parents.append(parent)
    for parent in parents:
        if rule.recursive:
            for root, dirs, files in os.walk(parent, followlinks=False):
                for name in files:
                    consider(ctx, rule, parent, os.path.join(root, name))
            continue
        try:
            entries = sorted(os.listdir(parent))
        except OSError:
            continue
        if wanted is not None:
            entries = [n for n in entries if os.path.realpath(os.path.join(parent, n)) in wanted]
        for name in entries:
            consider(ctx, rule, parent, os.path.join(parent, name))


def prune_worktrees(ctx):
    for repo in sorted(ctx.prune_repos):
        try:
            subprocess.run(["git", "-C", repo, "worktree", "prune"], capture_output=True,
                           text=True, timeout=120)
            ctx.log("worktree-prune", repo, "prune")
        except (OSError, subprocess.TimeoutExpired) as e:
            ctx.log("worktree-prune", repo, "error", reason=str(e))


def uv_prune(ctx):
    """uv's own pruner: drops unreachable cache entries only. Lock contention
    (a running `uv run` MCP server) is a skip, never a failure."""
    # launchd's PATH has no /opt/homebrew/bin, so look there too.
    uv = shutil.which("uv") or shutil.which("uv", path="/opt/homebrew/bin:/usr/local/bin")
    if ctx.mode != "apply" or not uv or os.environ.get("JANITOR_NO_UV"):
        return
    env = dict(os.environ, UV_LOCK_TIMEOUT="10")
    try:
        r = subprocess.run([uv, "cache", "prune"], capture_output=True, text=True,
                           timeout=300, env=env)
        ctx.log("uv-prune", ctx.home, "ok" if r.returncode == 0 else "skip",
                reason=(r.stderr or r.stdout).strip()[-200:])
    except (OSError, subprocess.TimeoutExpired) as e:
        ctx.log("uv-prune", ctx.home, "skip", reason=str(e))


def _gzip_copy(path, tmp, mode):
    """Gzip path into tmp, returning (sha256 hex, plain length). The caller
    removes tmp after an error below this function."""
    h = hashlib.sha256()
    size = 0
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
    try:
        raw = os.fdopen(fd, "wb")
    except Exception:
        os.close(fd)
        os.unlink(tmp)
        raise
    try:
        with raw:
            with gzip.GzipFile(fileobj=raw, mode="wb") as gz:
                with open(path, "rb") as src:
                    for chunk in iter(lambda: src.read(1 << 20), b""):
                        gz.write(chunk)
                        h.update(chunk)
                        size += len(chunk)
            raw.flush()
            os.fsync(raw.fileno())
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return h.hexdigest(), size


def _gzip_readback(path):
    """(sha256 hex, length) of the plain bytes a gzip file gives back."""
    h = hashlib.sha256()
    size = 0
    with gzip.open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def compress_audit(ctx):
    """Compress finished audit archives, but only a .gz that reads back exactly.

    The original is checked again after compression, so a file still being
    written is never replaced. Errors leave the original and are not delete
    errors: the run must not page for an archive it could not compress. A .gz past
    AUDIT_KEEP_DAYS is deleted; the rename keeps the log's own time, so that is its age.
    """
    folder = os.path.join(ctx.home, ".claude", "audit", "archive")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return
    # Every apply run holds the lock, so a temp file here is a killed run's half copy.
    # Its original is still in place: it goes only after the rename.
    for name in names:
        if re.search(r"\.log\.gz\.tmp-\d+$", name):
            try:
                os.unlink(os.path.join(folder, name))
            except OSError as e:
                ctx.log("audit-archive", os.path.join(folder, name), "error", reason=str(e)[:500])
    for name in names:
        if not name.endswith((".log", ".log.gz")):
            continue
        path = os.path.join(folder, name)
        try:
            st = os.lstat(path)
        except OSError as e:
            ctx.bump("audit-archive", "error")
            ctx.log("audit-archive", path, "error", reason=str(e)[:500])
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        if name.endswith(".gz"):
            if int((ctx.now - st.st_mtime) / DAY) > AUDIT_KEEP_DAYS:    # find's rounding
                try:
                    os.unlink(path)
                except OSError as e:
                    ctx.bump("audit-archive", "error")
                    ctx.log("audit-archive", path, "error", reason=str(e)[:500])
                    continue
                ctx.bump("audit-archive", "delete", st.st_size)
                ctx.log("audit-archive", path, "delete", nbytes=st.st_size,
                        reason="compressed audit log older than %d days" % AUDIT_KEEP_DAYS)
            continue
        if (ctx.now - st.st_mtime) / DAY <= AUDIT_COMPRESS_DAYS:
            continue
        gz = path + ".gz"
        if os.path.lexists(gz):
            ctx.bump("audit-archive", "skip")
            ctx.log("audit-archive", path, "skip",
                    reason="%s already exists; never overwritten" % gz)
            continue
        tmp = "%s.gz.tmp-%d" % (path, os.getpid())
        made = False
        try:
            digest, size = _gzip_copy(path, tmp, st.st_mode & 0o777)
            made = True
            read_digest, read_size = _gzip_readback(tmp)
            if (read_digest, read_size) != (digest, size):
                raise ValueError("gzip read-back differs: sha256 %s/%s, %d/%d bytes"
                                 % (read_digest, digest, read_size, size))
            now_st = os.lstat(path)
            if (now_st.st_ino, now_st.st_size, now_st.st_mtime_ns) != (
                    st.st_ino, st.st_size, st.st_mtime_ns):
                raise ValueError("the original changed while it was compressed")
            gz_size = os.path.getsize(tmp)
            os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
            os.rename(tmp, gz)
            made = False
            os.unlink(path)
        except Exception as e:
            if made:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            ctx.bump("audit-archive", "error")
            ctx.log("audit-archive", path, "error", reason=str(e)[:500])
            continue
        ctx.bump("audit-archive", "compress", st.st_size - gz_size)
        ctx.log("audit-archive", path, "compress", nbytes=st.st_size - gz_size,
                sha256=digest)


# ----------------------------------------------------------------------------
# OpenCode event log (ASK-7844)
#
# Founder 2026-12-21: "Should we trim the OpenCode database that we don't need?"
# then "Yeah, do that". ~/.local/share/opencode/opencode.db was 5.27 GB, 4.3 GB
# of it the append-only `event` table (874k rows); upstream has no retention
# (anomalyco/opencode 33356, 47223, 61664, closed not planned) and every
# fleet-run.sh build writes a new session. Proof the rows are not needed here:
# `opencode export` of one session was byte-identical before and after its 367
# event rows went, because the chat is read from `message` and `part`. That proof
# only covers a store with no sync, so each guard below refuses the cases it does
# not cover. A refusal is a logged skip, never a janitor error: a busy or odd db
# must not turn a scheduled run red. This rule only ever deletes `event` rows.

OPENCODE_EVENTS = "opencode-events"
OPENCODE_CHATS = "opencode-chats"
OPENCODE_RULES = (OPENCODE_CHATS, OPENCODE_EVENTS)
OPENCODE_IDLE_HOURS = 6.0
# For the steps of every rule of one run together; disk-janitor.json opencode_seconds overrides. The
# full VACUUM below has no limit: it cannot stop half way, and it runs once in the life of a database,
# because it sets auto_vacuum=INCREMENTAL. The one on this Mac has had it since December.
OPENCODE_SECONDS = 60.0
# VACUUM rewrites the whole file (it writes the used size twice), and
# SQLite reuses free pages for new events anyway. Under 1 GB of freelist the
# rewrite costs more than it returns; the first trim freed ~2.9 GB, a day of
# fleet runs frees far less, so the rewrite happens when a backlog is real.
OPENCODE_VACUUM_FREELIST_BYTES = GB     # disk-janitor.json opencode_vacuum_min_gb overrides
OPENCODE_SCHEMA = {"session": ("id", "time_updated"), "event": ("aggregate_id",),
                   "message": ("session_id",), "part": ("session_id",),
                   "workspace": ("id",), "session_share": ("session_id",)}


def _opencode_db(ctx):
    return os.path.join(ctx.home, ".local", "share", "opencode", "opencode.db")


def _opencode_number(ctx, key, default):
    try:
        return float(ctx.config.get(key, default))
    except (TypeError, ValueError):
        return float(default)


def _opencode_skip(ctx, name, why):
    ctx.counts.setdefault(name, {})["skip"] = 1
    ctx.log(name, _opencode_db(ctx), "skip", reason=why)
    return "%s: skip, %s" % (name, why)


def _opencode_connect(ctx, db):
    # --dry opens read-only, so the live proof cannot write the store.
    uri = "file:%s%s" % (db, "?mode=ro" if ctx.mode != "apply" else "")
    con = sqlite3.connect(uri, uri=True, timeout=2, isolation_level=None)
    con.execute("PRAGMA busy_timeout=2000")
    return con


def _opencode_sync_refusal(con):
    for table in ("workspace", "session_share"):
        if con.execute("SELECT 1 FROM %s LIMIT 1" % table).fetchone():
            return "refused: workspace or session_share rows exist; the export proof does not cover sync"
    return ""


def _opencode_db_open(ctx, db):
    """True when a live process holds the db, its WAL or its shm; None when the
    census failed (unknown is never "closed")."""
    if not ctx.live_ok:
        return None
    real = os.path.realpath(db)
    return any(_path_key(p) in ctx.live_set for p in (real, real + "-wal", real + "-shm"))


def _give_back_in_steps(con, page, until, pages=1000):
    """Return the db's empty pages to the disk, 1000 at a time, with a checkpoint after each.

    Works while a builder has the db open. It stops when a checkpoint is refused (a reader holds
    the WAL, which would then grow by each step) or when another writer is busy. The checkpoint is
    asked BEFORE the first step too: without that each run, one every 5 minutes on a full disk,
    added a step to a held WAL and gave nothing back (PR 1728, first read).
    After `until` (time.monotonic) no further step starts; the rest waits for the next run. 2 GB
    held up the run of 10:30 PM on 2027-01-01 for almost two minutes, before any other rule (ASK-8351)."""
    start = left = con.execute("PRAGMA freelist_count").fetchone()[0]
    why = ""

    def held():
        return con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]

    while left:
        try:
            if left == start and held():
                why = "; stopped, a reader holds the WAL"
                break
            con.execute("PRAGMA incremental_vacuum(%d)" % pages).fetchall()
            busy = held()
        except sqlite3.OperationalError as e:
            why = "; stopped, %s" % e
            break
        now = con.execute("PRAGMA freelist_count").fetchone()[0]
        if busy or now >= left:
            left, why = now, "; stopped, %s" % ("a reader holds the WAL" if busy else "no page came back")
            break
        left = now
        if left and time.monotonic() >= until:
            why = "; stopped, the time for this run is over"
            break
    return "gave back %.2f GB in steps%s" % ((start - left) * page / GB, why)


# OpenCode chats (ASK-8351). Founder 2027-01-01, on chats older than 7 days: "Delete and
# automate." 2,242 of 2,494 chats were that old, and the events rule never takes their text.
#
# It runs in every 2-hour and every low-disk run, with no once-a-day stamp: a builder often has the
# database open, and then the next try is in 2 hours, not the next day. With nothing due it costs
# one read of the session table.
OPENCODE_CHAT_DAYS = 7.0
OPENCODE_CHAT_BATCH = 25
OPENCODE_MIN_FREE_GB = 1.0      # a delete goes through the WAL first, so it needs some room
# Every table with rows of a chat, and its key. Any other set of tables is a refusal.
OPENCODE_CHAT_TABLES = (
    ("event", "aggregate_id"), ("event_sequence", "aggregate_id"), ("part", "session_id"),
    ("message", "session_id"), ("todo", "session_id"), ("session_context_epoch", "session_id"),
    ("session_input", "session_id"), ("session_message", "session_id"),
    ("session_share", "session_id"), ("session", "id"))


def _unknown_chat_tables(con):
    """What differs from OPENCODE_CHAT_TABLES, or "" when the database is the known one. A table that
    hangs on a message or a part counts too: its rows would be left behind."""
    known = set(t for t, _ in OPENCODE_CHAT_TABLES)
    have = set(r[1] for r in con.execute("PRAGMA table_info(session)"))
    found = set("session." + c for c in {"id", "parent_id", "directory", "time_updated"} - have)
    for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        cols = set(r[1].lower() for r in con.execute('PRAGMA table_info("%s")' % table))
        keys = set(r[2].lower() for r in con.execute('PRAGMA foreign_key_list("%s")' % table))
        if table == "session" or cols & {"session_id", "aggregate_id", "message_id", "part_id"} or keys & known:
            found.add(table)
    return ", ".join(sorted(found ^ known))


def _old_chats(con, cutoff_ms):
    """(families that go, old chats kept for a client folder, all chats). A family is every chat tied
    together by parent_id, also through a parent that is gone. It goes only when its newest chat is
    old, and stays when one of them ran in a client folder or does not say where it ran."""
    rows = con.execute("SELECT id, parent_id, directory, time_updated FROM session").fetchall()
    root = dict((r[0], r[0]) for r in rows)

    def top(i):
        while root[i] != i:
            i = root[i]
        return i

    for i, parent, _, _ in rows:
        if parent:
            root.setdefault(parent, parent)
            root[top(i)] = top(parent)
    families = {}
    for row in rows:
        families.setdefault(top(row[0]), []).append(row)
    go, client = [], 0
    for family in families.values():
        if not all(isinstance(r[3], (int, float)) and r[3] < cutoff_ms for r in family):
            continue
        if any(not r[2] or "/consulting/projects/" in (r[2] + "/").lower() for r in family):
            client += len(family)
        else:
            go.append([r[0] for r in family])
    return go, client, len(rows)


def _opencode_held_now(ctx, db):
    """_opencode_db_open, asked again: the census is from the start of the run. We have the db open
    ourselves, so an answer without our own pid is no answer (None), and so is one with a warning."""
    if "JANITOR_LIVE" in os.environ:
        return _opencode_db_open(ctx, db)
    files = [p for p in (db, db + "-wal", db + "-shm") if os.path.exists(p)]
    try:
        r = subprocess.run(["lsof", "-t"] + files, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    pids = set(r.stdout.split())
    # Exit 1 is an answer too: one of the files is not open.
    clear = r.returncode in (0, 1) and not r.stderr.strip() and str(os.getpid()) in pids
    return len(pids) > 1 if clear else None


def _no_chat_delete(ctx, db, held):
    """Why no chat may be deleted now, or ""."""
    if held is None:
        return "lsof failed; cannot tell if opencode has the db open"
    if held:
        return "an opencode process has the db open"
    free = free_gb(os.path.dirname(db))
    return "%.2f GB free, a delete needs %g" % (free, OPENCODE_MIN_FREE_GB) if free < OPENCODE_MIN_FREE_GB else ""


def _delete_old_chats(ctx, con, db, cutoff_ms, until):
    """(number deleted, why it stopped early or ""), in batches of whole families."""
    gone = 0
    while True:
        why = _no_chat_delete(ctx, db, _opencode_held_now(ctx, db))
        if why or (gone and time.monotonic() >= until):
            return gone, why or "the time for this run is over"
        try:
            con.execute("BEGIN IMMEDIATE")
            # Read again under the write lock: a chat that was continued since the last look stays.
            batch = []
            for family in _old_chats(con, cutoff_ms)[0]:
                if len(batch) < OPENCODE_CHAT_BATCH:
                    batch += family
            for table, key in OPENCODE_CHAT_TABLES:
                con.executemany("DELETE FROM %s WHERE %s = ?" % (table, key), [(i,) for i in batch])
            con.execute("COMMIT")
            gone += len(batch)
            if not batch:
                return gone, ""
            if con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                return gone, "a reader holds the WAL"
        except sqlite3.OperationalError as e:
            con.rollback()
            return gone, "sqlite: %s" % e


def opencode_chat_trim(ctx, until, vac_min):
    """Delete the chats with no change in OPENCODE_CHAT_DAYS and give their space back. Returns the
    one report line: counts only, because the log is no place for a chat's title or folder."""
    name, db = OPENCODE_CHATS, _opencode_db(ctx)
    if not os.path.isfile(db):
        return _opencode_skip(ctx, name, "no opencode db")
    try:
        con = _opencode_connect(ctx, db)
    except sqlite3.Error as e:
        return _opencode_skip(ctx, name, "cannot open (%s)" % e)
    try:
        odd = _unknown_chat_tables(con)
        why = "schema: not the known tables: " + odd if odd else (
            _opencode_sync_refusal(con) or _no_chat_delete(ctx, db, _opencode_db_open(ctx, db)))
        if why:
            return _opencode_skip(ctx, name, why)
        cutoff_ms = int((ctx.now - OPENCODE_CHAT_DAYS * 86400) * 1000)
        go, client, total = _old_chats(con, cutoff_ms)
        size0, count, verb = os.path.getsize(db), sum(len(f) for f in go), "would delete"
        if ctx.mode == "apply":
            verb = "deleted"
            if go:
                count, why = _delete_old_chats(ctx, con, db, cutoff_ms, until)
            if why and not count:
                return _opencode_skip(ctx, name, why)
            # Here too, also with no chat due: the events rule gives nothing back once it refuses,
            # and it refuses when no message is left.
            page, empty, steps = (con.execute("PRAGMA " + p).fetchone()[0]
                                  for p in ("page_size", "freelist_count", "auto_vacuum"))
            if steps == 2 and empty * page >= vac_min / 10:
                why += ("; " if why else "") + _give_back_in_steps(con, page, until)
        size1 = os.path.getsize(db)
        ctx.counts[name] = {"chats": count, "kept-client": client}
        if size0 > size1:
            ctx.bytes[name] = size0 - size1
        line = "%s %d of %d chats, no change in %g days; kept %d as old in client folders; db %.2f -> %.2f GB%s" % (
            verb, count, total, OPENCODE_CHAT_DAYS, client, size0 / GB, size1 / GB, "; " + why if why else "")
        ctx.log(name, db, "trim" if ctx.mode == "apply" else "plan", nbytes=size0 - size1, reason=line)
        return "%s: %s" % (name, line)
    except sqlite3.Error as e:
        return _opencode_skip(ctx, name, "sqlite: %s" % e)
    finally:
        con.close()


def opencode_trim(ctx, names):
    """The named rules on this one database, with one time limit and one least size worth giving back."""
    until = time.monotonic() + _opencode_number(ctx, "opencode_seconds", OPENCODE_SECONDS)
    vac_min = _opencode_number(ctx, "opencode_vacuum_min_gb", OPENCODE_VACUUM_FREELIST_BYTES / GB) * GB
    rules = {OPENCODE_CHATS: opencode_chat_trim, OPENCODE_EVENTS: opencode_event_trim}
    return "\n  ".join(rules[n](ctx, until, vac_min) for n in OPENCODE_RULES if n in names)


def opencode_event_trim(ctx, until, vac_min):
    """Delete `event` rows of OpenCode sessions idle over opencode_idle_hours,
    then VACUUM when the freelist is worth it. Returns the one report line."""
    name = OPENCODE_EVENTS
    db = _opencode_db(ctx)
    if not os.path.isfile(db):
        ctx.log(name, db, "skip", reason="no opencode db")
        return "%s: skip, no db at %s" % (name, db)
    idle_h = _opencode_number(ctx, "opencode_idle_hours", OPENCODE_IDLE_HOURS)
    try:
        con = _opencode_connect(ctx, db)
    except sqlite3.Error as e:
        return _opencode_skip(ctx, name, "cannot open (%s)" % e)
    try:
        for table, cols in sorted(OPENCODE_SCHEMA.items()):
            have = set(r[1] for r in con.execute("PRAGMA table_info(%s)" % table))
            missing = [c for c in cols if c not in have]
            if missing:
                return _opencode_skip(ctx, name, "schema: %s lacks %s" % (table, ",".join(missing)))
        n = dict((t, con.execute("SELECT count(*) FROM (SELECT 1 FROM %s LIMIT 1)" % t).fetchone()[0])
                 for t in ("message", "part"))
        if not n["message"] or not n["part"]:
            return _opencode_skip(ctx, name, "refused: message or part is empty; events may be the only copy")
        why = _opencode_sync_refusal(con)
        if why:
            return _opencode_skip(ctx, name, why)
        cutoff_ms = int((ctx.now - idle_h * 3600) * 1000)
        ids = [r[0] for r in con.execute(
            "SELECT id FROM session WHERE time_updated < ? ORDER BY time_updated", (cutoff_ms,))]
        rows = con.execute("SELECT count(*) FROM event WHERE aggregate_id IN "
                           "(SELECT id FROM session WHERE time_updated < ?)", (cutoff_ms,)).fetchone()[0]
        page = con.execute("PRAGMA page_size").fetchone()[0]
        size0 = os.path.getsize(db)
        deleted = 0
        if ctx.mode == "apply":
            for k, sid in enumerate(ids, 1):
                deleted += con.execute("DELETE FROM event WHERE aggregate_id = ?", (sid,)).rowcount
                if k % 25 == 0:
                    # A 4 GB delete in one go grew the WAL to GBs; checkpoint as it goes.
                    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        # A dry run deletes nothing, so it reports the freelist as it is now.
        freelist = con.execute("PRAGMA freelist_count").fetchone()[0] * page
        held = _opencode_db_open(ctx, db)
        # Not the file's length: rows a killed builder left in the WAL are not in it yet.
        used = con.execute("PRAGMA page_count").fetchone()[0] * page - freelist
        stop = floor_gb()
        steps = con.execute("PRAGMA auto_vacuum").fetchone()[0] == 2
        if steps and freelist >= vac_min / 10:
            vac = _give_back_in_steps(con, page, until) if ctx.mode == "apply" else (
                "would give back %.2f GB in steps" % (freelist / GB))
        elif freelist < vac_min:
            vac = "no vacuum (freelist %.2f GB < %.2f GB)" % (freelist / GB, vac_min / GB)
        elif held is None:
            vac = "no vacuum (lsof census failed; cannot tell if opencode has the db open)"
        elif held:
            vac = "no vacuum (an opencode process has the db open)"
        elif free_gb(os.path.dirname(db)) - 2 * used / GB < stop:
            # The rewrite goes to a temp file and then through the WAL (measured, ASK-7562).
            # The old check asked for the db's size once and left nothing for the fleet's stop:
            # on 2026-12-24 it would have run at 6 GB free and written 4.6 GB.
            vac = "no vacuum (it writes %.2f GB and must leave %g GB free)" % (2 * used / GB, stop)
        elif ctx.mode != "apply":
            vac = "would vacuum (freelist %.2f GB)" % (freelist / GB)
        else:
            # From here on the empty pages go back in steps, and no full rewrite is needed again.
            con.execute("PRAGMA auto_vacuum=INCREMENTAL")
            con.execute("VACUUM")
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            vac = "vacuumed"
        size1 = os.path.getsize(db)
        ctx.counts[name] = {"sessions": len(ids), "rows": deleted if ctx.mode == "apply" else rows}
        if size0 > size1:
            ctx.bytes[name] = size0 - size1
        verb = "deleted" if ctx.mode == "apply" else "would delete"
        ctx.log(name, db, "trim" if ctx.mode == "apply" else "plan", nbytes=size0 - size1,
                reason="%s %d event rows from %d sessions idle over %gh; %s" % (
                    verb, ctx.counts[name]["rows"], len(ids), idle_h, vac))
        return "%s: %s %d event rows from %d sessions idle over %gh; db %.2f GB; %s" % (
            name, verb, ctx.counts[name]["rows"], len(ids), idle_h, size1 / GB, vac)
    except sqlite3.Error as e:
        # "database is locked" after the 2s busy timeout lands here: skip this run.
        return _opencode_skip(ctx, name, "sqlite: %s" % e)
    finally:
        con.close()


def free_gb(path):
    fake = os.environ.get("JANITOR_FREE_GB")
    if fake:
        return float(fake)
    try:
        return float(_fleet_floor()[1].free_gb(path))   # the reading that stops the fleet
    except Exception:
        pass   # floor_gb() already said why; the same count, so no module is not no janitor
    try:
        return shutil.disk_usage(path).free / GB
    except OSError:
        return -1.0


def take_lock(home):
    """ONE WRITER. The floor job (every 5 min) and the full cleanup job can start
    together; two rmtree walks over one tree turn every second delete into an
    error and an alert. The kernel drops an flock when its holder dies, so a
    killed run never wedges the next one. Returns the open handle, or None."""
    d = _kipi_dir(home)
    try:
        if not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        fh = open(os.path.join(d, "disk-janitor.lock"), "a")
    except OSError:
        return None
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def _floor_state_path(home):
    return os.path.join(_kipi_dir(home), "disk-janitor-floor.json")


def load_floor_state(home):
    try:
        with open(_floor_state_path(home)) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_floor_state(home, state):
    """Written only while take_lock() is held: tmp + rename, one writer."""
    path = _floor_state_path(home)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w") as fh:
        json.dump(state, fh, sort_keys=True)
    os.replace(tmp, path)


def hard_floor(ctx, free, listed="disk-janitor-last-apply.log"):
    """Log, never page, under HARD_FLOOR_GB. Returns True when it logged. listed is the
    name of this run's list of what is left.
    The page this replaced went through slack-notify.sh to alert-to-linear,
    whose disk-low route refuses it as "no consumer" (noise.log): it reached
    nobody, and the founder's 2026-12-21 ruling bars a ticket for a free-disk
    level anyway (ASK-7790). So the hard_paged episode state went with it."""
    if free < 0 or free >= HARD_FLOOR_GB:
        return False
    line = ("disk-janitor: HARD FLOOR internal disk at %.2f GB free after cleanup, under the %.0f GB "
            "hard floor; jobs that write to disk will fail. Junk rules are exhausted; see "
            "~/.config/kipi/%s run %s for what is left; %s" % (
                free, HARD_FLOOR_GB, listed, ctx.run_id, memory_cause()))
    ctx.log("floor", "", "hard-floor", reason=line)
    print(line)
    return True


def alert_delete_errors(ctx):
    """One alert for one path. Returns True when every failed path has had its alert.

    ASK-7790: the line went out once per run, so one leftover paged on every low-disk
    run. alert-to-linear.py folds the repeats into one ticket, but each one still counts
    there and can comment. The paths already said live in the floor state file; both
    apply entries hold the lock, so it keeps one writer. A path that is gone is dropped,
    and the same name failing again later is a new failure."""
    state = load_floor_state(ctx.home)
    said = state.get("delete_errors")
    said = said if isinstance(said, dict) else {}
    # A run that saved nothing says nothing about the store, so only a save forgets it.
    keep = dict((p, t) for p, t in said.items() if p in ctx.failed or os.path.lexists(p)
                or (p == SAVE_STORE and not ctx.store_works))
    # The line names one: the store first, because every other folder waits for it.
    new = sorted((p for p in ctx.failed if p not in keep), key=lambda p: (p != SAVE_STORE, p))
    sent = True
    if new:
        sent = notify(ctx, "disk-janitor: %d delete errors on run %s; see ~/.config/kipi/disk-janitor.log; "
                           "first: %s (%s)" % (len(new), ctx.run_id, new[0], ctx.failed[new[0]][:400]))
        if sent:
            keep.update((p, _iso(time.time())) for p in new)
    if keep != said:
        state["delete_errors"] = keep
        save_floor_state(ctx.home, state)
    return sent


def notify(ctx, line):
    """True when slack-notify.sh took the line. Its exit 1 means the ticket was not
    filed; this used to log "sent" for that too."""
    if os.environ.get("JANITOR_NO_NOTIFY") == "1":
        ctx.log("notify", "", "suppressed", reason=line)
        return False
    repo = os.environ.get("JANITOR_REPO") or os.path.join(ctx.home, "projects", "kipi-system")
    script = os.path.join(repo, "q-system", ".q-system", "scripts", "slack-notify.sh")
    if not os.path.exists(script):
        ctx.log("notify", script, "missing", reason=line)
        return False
    try:
        r = subprocess.run(["bash", script, line], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        ctx.log("notify", script, "error", reason=str(e))
        return False
    if r.returncode != 0:
        ctx.log("notify", script, "error", reason="exit %d: %s" % (r.returncode, line))
        return False
    ctx.log("notify", script, "sent", reason=line)
    return True


# ----------------------------------------------------------------------------
# entry

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry", action="store_true", help="plan only (default)")
    g.add_argument("--apply", action="store_true", help="delete")
    g.add_argument("--floor-check", action="store_true",
                   help="run --apply only when free space is under low_disk_gb(--floor-gb) (launchd, every 5 min)")
    ap.add_argument("--low-disk", action="store_true",
                    help="with --dry: plan with the ages and gates of the low-disk run")
    ap.add_argument("--rules", default="", help="comma-separated subset of rule names")
    ap.add_argument("--list", action="store_true", help="print the rules and exit")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    ap.add_argument("--floor-gb", type=float, default=None, help="the fleet's stop (default: its config)")
    ap.add_argument("--saves", action="store_true",
                    help="only the salvage store: prove each save and drop it when it is elsewhere or temp")
    args = ap.parse_args(argv)
    if args.low_disk and (args.apply or args.floor_check):
        ap.error("--low-disk is a plan; it goes with --dry only")
    if args.saves and args.floor_check:
        ap.error("--saves runs alone; it does not go with --floor-check")
    if args.floor_gb is None:
        args.floor_gb = floor_gb()

    if args.list:
        for r in RULES:
            print("%-26s %-4s age>=%-5s git=%s open=%s  %s" % (
                r.name, r.kind, "%gd" % r.min_age_days, r.git_gate, r.open_files_gate, ", ".join(r.parents)))
        print("%-26s rows idle>=%gh (opencode_idle_hours)  ~/.local/share/opencode/opencode.db" % (
            OPENCODE_EVENTS, OPENCODE_IDLE_HOURS))
        print("%-26s chats age>=%gd  ~/.local/share/opencode/opencode.db" % (OPENCODE_CHATS, OPENCODE_CHAT_DAYS))
        print("low-disk run starts under %g GB free (the fleet stops at %g GB)" % (
            low_disk_gb(args.floor_gb), args.floor_gb))
        return 0

    wanted = [s.strip() for s in args.rules.split(",") if s.strip()]
    rules = [r for r in RULES if not wanted or r.name in wanted]
    args.opencode = [n for n in OPENCODE_RULES if not wanted or n in wanted]
    unknown = set(wanted) - set(r.name for r in RULES) - set(OPENCODE_RULES)
    if unknown:
        print("unknown rules: %s" % ", ".join(sorted(unknown)), file=sys.stderr)
        return 2

    if args.floor_check:
        return floor_check(args, rules)
    if not args.apply:
        return run_janitor("dry", rules, args, trigger="floor" if args.low_disk else "run")
    lock = take_lock(_home())
    if lock is None:
        _locked(_home())
        return 0
    try:
        return run_janitor("apply", rules, args)
    finally:
        lock.close()


def _locked(home):
    _append_json(_log_path(home), {"ts": _iso(time.time()), "rule": "lock", "path": "", "action": "skip",
                                   "reason": "another disk-janitor run holds disk-janitor.lock"})
    print("disk-janitor: another run holds the lock; nothing done")


def take_released(home, state, args, rules):
    """What a floor check does when no low-disk run is due: take the folders whose owner said
    they are done. 20 GB marked at 4:15 PM on 2026-12-23 waited for the disk to run short.

    One glob when there is no marker. A folder the gate or the proof kept is asked again after
    FLOOR_COOLDOWN_S, or at once when it is marked again: the proof of that folder read for 12
    minutes. One a process holds never reached the gate, so the next check asks again."""
    rule = next((r for r in rules if r.name == "scratch-released"), None)
    if rule is None:
        return 0
    waiting = {}
    for marker in glob.glob(os.path.join(_claude_tmp(), "*", "*", "scratchpad", "*", RELEASE_MARKER)):
        folder = os.path.dirname(marker)
        try:
            if not os.path.islink(folder):      # the rule never takes one, so it would ask for ever
                waiting[folder] = os.lstat(marker).st_ctime_ns
        except OSError:
            pass
    asked = state.get("released_asked")
    asked = dict((p, v) for p, v in (asked if isinstance(asked, dict) else {}).items()
                 if waiting.get(p) == v[0] and _now() - v[1] < FLOOR_COOLDOWN_S)
    due = set(waiting) - set(asked)
    if not due:
        return 0
    only, reached = copy.copy(rule), set()
    only.listed = lambda ctx: set(os.path.realpath(p) for p in due)
    only.own_gate = rule.gate       # take_parts asks which gate this is

    def gate(ctx, path):
        reached.add(path)
        return rule.gate(ctx, path)

    only.gate = gate
    args.opencode = False
    rc = run_janitor("apply", [only], args, trigger="released")
    state = load_floor_state(home)      # the run writes its alerts there
    asked.update((p, [waiting[p], _now()]) for p in due if p in reached and os.path.lexists(p))
    state["released_asked"] = asked
    save_floor_state(home, state)
    return rc


def grown_scratch(seconds=20):
    """The scratch folder whose files took the most disk in the last 30 minutes, or None.

    worktree-disk-floor.py names it when it refuses (ASK-7562). It is measured here and only
    read there: that hook has 5 seconds, and a hook that runs out lets the command through.
    By change time, so a copy that kept its old dates counts. 2.3 s on the real folders."""
    end, since, best = time.monotonic() + seconds, time.time() - 1800, None
    for top in glob.glob(os.path.join(glob.escape(_claude_tmp()), "*", "*", "scratchpad", "*")):
        grown = 0
        for folder, dirs, files in os.walk(top):
            if time.monotonic() > end:
                break
            for name in files:
                try:
                    st = os.lstat(os.path.join(folder, name))
                except OSError:
                    continue
                if st.st_ctime >= since:
                    grown += st.st_blocks * 512
        if grown >= 2 ** 20 and (best is None or grown > best["bytes"]):
            best = {"path": top, "bytes": grown, "session": top.split(os.sep)[-3], "at": time.time()}
    return best


LEFTOVER_AGE_S = 3600.0
LEFTOVER_WAIT_S = 10.0
# The marks of Claude, Codex and fleet-run; CODEX_COMPANION_*, CODEX_HOME and KIPI_* are in programs that are no run.
LEFTOVER_MARKS = re.compile(
    r"(?:^|\s)(?:CLAUDECODE|CLAUDE_CODE_SESSION_ID|CLAUDE_PID|CODEX_SANDBOX|CODEX_SANDBOX_NETWORK_DISABLED|"
    r"CODEX_THREAD_ID|CODEX_SESSION_ID|CODEX_CI|OPENCODE|OPENCODE_PID)=")
# The box of Kimi and Ergo hands over only TMPDIR, so the folder of a run counts too. A launchd job is no mark: macOS
# gives its name to the job's own program, and what that starts carries XPC_SERVICE_NAME=0.
LEFTOVER_RUN = re.compile(
    r"(?:^|[\s=:'\"])(/[^\s=:'\"]*/(?:opencode/+build-([0-9]+)|review-scratch/+(?:run|ctx))\.[A-Za-z0-9]+)")


def _leftover_run(*args):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=30,
                           env=dict(os.environ, LC_ALL="C", TZ="UTC"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def _leftover_state(pid, start):
    if not _pid_alive(pid):
        return "gone"
    out = _leftover_run("ps", "-p", str(pid), "-o", "stat=,lstart=")
    try:
        words = out.split()
        if words[0].startswith("Z"):
            return "gone"
        born = calendar.timegm(time.strptime(" ".join(words[1:6]), "%a %b %d %H:%M:%S %Y"))
    except (AttributeError, IndexError, ValueError):
        return "unknown" if _pid_alive(pid) else "gone"
    return "same" if born == start else "gone"


def _leftover_rows():
    out = _leftover_run("ps", "-axww", "-o", "pid=,ppid=,uid=,rss=,lstart=,command=")
    if out is None:
        return None
    rows = []
    for line in filter(str.strip, out.splitlines()):
        w = line.split(None, 9)
        try:
            start = calendar.timegm(time.strptime(" ".join(w[4:9]), "%a %b %d %H:%M:%S %Y"))
            rows.append(dict(zip(("pid", "ppid", "uid", "rss_kb"), map(int, w[:4])), start=start, command=w[9]))
        except (IndexError, ValueError):
            rows.append(dict(pid=0, ppid=0, uid=-1, rss_kb=0, start=0, command=line.strip()))
    return rows


def _leftover_place(path, home):
    p = os.path.normpath(path)
    if p.startswith(("/tmp/", "/var/")):
        p = "/private" + p
    if ".app/" in p:
        return False
    home = os.path.normpath(home).rstrip("/")
    parents = (parent.replace("{HOME}", home) + "/*" for rule in RULES
               if rule.git_gate or rule.name == "review-scratch-runs" for parent in rule.parents)
    return bool(re.match(r"^/private/(tmp/|var/folders/[^/]+/[^/]+/T/).+", p)
                or re.match(re.escape(home) + r"/(.+/)?(wt|worktrees|kipi-lanes|_worktrees|[^/]+-worktrees)/", p)
                or any(fnmatch.fnmatchcase(p, parent) for parent in parents))


def _leftover_file(row, cwd):
    words = iter(row["command"].split())
    exe = next(words)
    name = os.path.basename(exe).lower()
    shell = name.lstrip("-") if name.lstrip("-") in ("bash", "sh", "zsh") else ""
    python = re.fullmatch(r"python[0-9.]*", name) is not None

    def done(kind, path=""):
        return kind, os.path.join(cwd() or "", path) if kind == "script" and not os.path.isabs(path) else path

    if not python and not shell:
        return done("program", exe)
    for w in words:
        if w.startswith("--"):
            continue
        if not w.startswith("-"):
            return done("script", w)
        # The value of an option is neither a script nor a -c: -Wignore::DeprecationWarning, -o pipefail.
        option = re.search(r"[co]" if shell else r"[cmWXQ]", w[1:])
        letter = option.group() if option else ""
        value = (w[1:][option.end():] or next(words, "")) if letter and letter != "c" else ""
        if letter == "c":
            return done("module" if shell in ("sh", "zsh") else "one-liner", "bash -c" if shell else "python -c")
        if letter == "m":
            return done("module", value)
    return done("module")


def _leftover_sessions(home):
    sessions = set()
    folder = os.path.join(home, ".claude", "sessions")
    for name, text in _leftover_texts(folder, ".json"):
        if name[:-5].isdigit() and not _pid_alive(int(name[:-5])):
            continue
        data = json.loads(text)
        if _pid_alive(int(data["pid"])):
            sid = str(data["sessionId"])
            sessions.update((sid, short_session_id(sid)))
    return sessions


def _leftover_texts(folder, end):
    texts = []
    for name in (n for n in os.listdir(folder) if n.endswith(end)):
        try:
            texts.append((name, Path(folder, name).read_text(errors="replace")))
        except FileNotFoundError:
            continue
    return texts


def _leftover_lanes(home):
    lanes = []
    for name, text in _leftover_texts(os.path.join(home, ".config", "kipi", "lanes"), ".json"):
        lane = json.loads(text)
        if lane.get("ended"):
            continue
        until = calendar.timegm(time.strptime(lane["until"], "%Y-%m-%dT%H:%M:%SZ"))
        tree = str(lane.get("worktree") or "")
        if os.path.isdir(os.path.join(tree, ".git")):
            tree = ""       # a lane marked on the shared checkout would hold every program started there
        if until > _now():
            lanes.append((str(lane.get("issue", "")), tree))
    return lanes


def _leftover_facts(home):
    try:
        rows, launch = _leftover_rows(), _leftover_run("launchctl", "list")
        if rows is None or launch is None:
            return None
        jobs = {int(w[0]) for w in (line.split() for line in launch.splitlines()) if w and w[0].isdigit()}
        plists = _leftover_texts(os.path.join(home, "Library", "LaunchAgents"), ".plist")
        return dict(rows=rows, jobs=jobs, plists="\n".join(text for name, text in plists),
                    sessions=_leftover_sessions(home), lanes=_leftover_lanes(home))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


# The environment holds keys, so it is searched and never printed.
def _leftover_look(pid, command):
    out = (_leftover_run("ps", "-E", "-ww", "-p", str(pid), "-o", "command=") or "").strip()
    if not out.startswith(command):
        return None, None
    env = out[len(command):].strip()
    out = _leftover_run("lsof", "-a", "-p", str(pid), "-Fn") or ""
    match = re.search(r"^fcwd\nn(/.*)", out, re.M)
    if match is None:
        return None, None
    return env, [match.group(1)] + re.findall(r"^n(/.*)$", out, re.M)


def _leftover_run_lives(text):
    found = list(LEFTOVER_RUN.finditer(text))
    for match in found:
        folder, pid = match.group(1, 2)
        try:
            pid = int(pid or Path(folder, ".review-pid").read_text())
        except FileNotFoundError:
            if not os.path.lexists(folder):
                continue
            return True
        except (OSError, ValueError):
            return True
        if _pid_alive(pid):
            return True
    return False if found else None


# An unanswered check keeps the program: a wrong stop ends live work and a wrong keep only costs memory.
def _leftover_verdict(row, facts, home, look=_leftover_look):
    env, paths = look(row["pid"], row["command"])
    readable = env is not None
    if env is None:
        env, paths = "", []
    kind, path = _leftover_file(row, lambda: paths[0] if paths else "")
    if kind == "module" and _leftover_place(row["command"].split()[0], home):
        kind, path = "program", row["command"].split()[0]
    what = (kind + " " + path).strip()
    age = _now() - row["start"]
    text = " ".join([env, row["command"]] + paths)
    owners = re.findall(r"(?:^|\s)(?:CLAUDE_PID|OPENCODE_PID)=([0-9]+)(?=\s|$)", env)
    run_lives = _leftover_run_lives(text)
    codex = any(not k.startswith("COMPANION") for k in re.findall(r"(?:^|\s)CODEX_([^=\s]+)=", env))
    lane = next(((i, w) for i, w in facts["lanes"] if (w and w in text)
                 or (i and re.search(re.escape(i) + r"(?![0-9])", text, re.I))), ("", ""))
    named = re.compile(r"(?<![0-9])%s(?![0-9])" % row["pid"])
    ours = (LEFTOVER_MARKS.search(env)
            or re.search(r"/claude-[0-9]+/", " ".join([row["command"]] + paths))
            or run_lives is not None)
    reason = next((why for bad, why in [
        (row["pid"] in facts["jobs"], "a launchd job"),
        ((kind != "one-liner" and not _leftover_place(path, home)) or kind == "module",
         "its file is not in a temp, scratch, review or worktree folder"),
        (age < LEFTOVER_AGE_S, "younger than an hour"),
        (kind in ("script", "program") and path and path in facts["plists"], "a launchd plist names it"),
        (kind == "one-liner" and ".app/" in row["command"].split(None, 1)[1], "it names an app"),
        (any(sid in text for sid in facts["sessions"]), "its session is open"),
        (any(_pid_alive(int(n)) for n in owners) or run_lives, "its run still works"),
        (codex and any(os.path.basename(r["command"].split()[0]) == "codex" for r in facts["rows"]
                       if r["command"].split()), "a Codex session is open"),
        (any(lane), "lane %s is open" % lane[0]),
        (any(r is not row and named.search(r["command"]) for r in facts["rows"]), "another program names it"),
        (not readable or not ours, "its owner cannot be read" if not env else "no run of ours started it"),
    ] if bad), "")
    return ((False, what, reason) if reason else
            (True, what, "its parent is gone, its run has ended, %.1f h old" % (age / 3600)))


def leftover_programs(home):
    facts = _leftover_facts(home)
    if facts is None:
        return None
    out = []
    for row in facts["rows"]:
        age = _now() - row["start"]
        if (row["ppid"] != 1 or row["uid"] != os.getuid() or row["pid"] == os.getpid()
                or not row["command"].split() or age < LEFTOVER_AGE_S):
            continue
        exe = row["command"].split()[0]
        tool = re.fullmatch(r"python[0-9.]*|-?(bash|sh|zsh)", os.path.basename(exe).lower())
        if not tool and (exe.startswith(("/System/", "/usr/", "/sbin/", "/bin/", "/Library/")) or ".app/" in exe):
            continue
        stop, what, why = _leftover_verdict(row, facts, home, look=_leftover_look)
        out.append(dict(pid=row["pid"], start=row["start"], age_h=round(age / 3600, 1),
                        mb=round(row["rss_kb"] / 1024.0, 1), what=what, stop=stop, why=why))
    return out


def stop_leftovers(items, wait_s=LEFTOVER_WAIT_S):
    answer, waiting = {}, {}

    def send(pid, sig):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            return "gone"
        except OSError as e:
            return "error: %s" % e
        return "SIGTERM" if sig == signal.SIGTERM else "SIGKILL"

    def settle(seconds):
        deadline = time.monotonic() + seconds
        while waiting and time.monotonic() < deadline:
            time.sleep(0.1)
            for pid, start in list(waiting.items()):
                if _leftover_state(pid, start) == "gone":
                    del waiting[pid]

    for item in items:
        pid, start = item["pid"], item["start"]
        state = "unknown" if start is None else _leftover_state(pid, start)
        if state != "same":
            answer[pid] = "gone" if state == "gone" else "unknown: its start cannot be read"
            continue
        answer[pid] = send(pid, signal.SIGTERM)
        if answer[pid] == "SIGTERM":
            waiting[pid] = start
    settle(wait_s)
    for pid, start in list(waiting.items()):
        state = _leftover_state(pid, start)
        last = send(pid, signal.SIGKILL) if state == "same" else state
        answer[pid] = {"gone": "SIGTERM", "unknown": "unknown: not read after SIGTERM"}.get(last, last)
        if last != "SIGKILL":
            del waiting[pid]
    settle(2)
    answer.update((pid, "unknown: still there after SIGKILL") for pid in waiting)
    return answer


def clear_leftovers(home, wait_s=LEFTOVER_WAIT_S):
    real_home, allowed = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir), None
    if home != real_home or "JANITOR_NOW" in os.environ:
        named = os.environ.get("JANITOR_LEFTOVER_PIDS", "")
        allowed = {int(x) for x in named.split(",") if x.strip().isdigit() and int(x) > 0}
        if not allowed:
            return
    items = leftover_programs(home)
    listed = os.path.join(_kipi_dir(home), "disk-janitor-last-leftovers.log")
    _reset_log(listed)      # before any stop: a stop that cannot be logged must not happen
    if items is None:
        _append_json(listed, dict(ts=_iso(_now()), rule="leftover-program", action="unknown"))
        return
    targets = [x for x in items if x["stop"] and (allowed is None or x["pid"] in allowed)]
    config, switch = load_config(home)
    enabled = config.get("leftovers_apply") is not False and (bool(config) or not os.path.lexists(switch))
    results = stop_leftovers(targets, wait_s) if targets and enabled else {}

    def record(path, item, action, **more):
        _append_json(path, dict(more, ts=_iso(_now()), rule="leftover-program", action=action, path=item["what"],
                                pid=item["pid"], age_h=item["age_h"], mb=item["mb"], reason=item["why"]))

    for item in items:
        result = results.get(item["pid"], "gone")
        if result == "gone":
            record(listed, item, "listed")
            continue
        action = "stopped" if result in ("SIGTERM", "SIGKILL") else result.split(":")[0]
        record(_log_path(home), item, action, signal=result)
        if action == "stopped":
            print("disk-janitor: stopped leftover program %s (%s): %s" % (item["pid"], item["what"], item["why"]))


def floor_check(args, rules):
    """The floor trigger. Cheap when there is room: one statvfs, a lock and a look for
    released folders (take_released), no census, no log line. Under low_disk_gb() it runs a
    full --apply at most once per FLOOR_COOLDOWN_S; under HARD_FLOOR_GB it runs on every check. A run that started
    above the fleet's stop does not hold back the first one under it (ASK-7790)."""
    home = _home()
    lock = take_lock(home)
    if lock is None:
        return 0
    try:
        # A leftover fault must not stop the disk check.
        try:
            clear_leftovers(home)
        except Exception as e:
            _append_json(_log_path(home), dict(ts=_iso(_now()), rule="leftover-program",
                                               action="error", reason=repr(e)))
        free = free_gb(home)
        state = load_floor_state(home)
        if free < 0:
            return 0
        if free >= low_disk_gb(args.floor_gb):
            return take_released(home, state, args, rules)
        state["grew"] = grown_scratch()
        save_floor_state(home, state)
        last = float(state.get("last_floor_run") or 0)
        crossed = free < args.floor_gb <= float(state.get("last_floor_free_gb") or 0)
        if free >= HARD_FLOOR_GB and not crossed and _now() - last < FLOOR_COOLDOWN_S:
            return take_released(home, state, args, rules)
        state["last_floor_run"] = _now()
        state["last_floor_free_gb"] = round(free, 2)
        state["memory_cause"] = memory_cause()   # ASK-7790: a field, never a ticket
        save_floor_state(home, state)
        return run_janitor("apply", rules, args, trigger="floor")
    finally:
        lock.close()


def _summary_kept(ctx, label, entries):
    more = len(entries) - 3
    where = os.path.basename(_looked_at_path(ctx))
    return "; %s: %d (%s%s)" % (label, len(entries), "; ".join(entries[:3]),
                                "; %d more in %s" % (more, where) if more > 0 else "")


def run_janitor(mode, rules, args, trigger="run"):
    ctx = Ctx(mode, rules, trigger)
    ctx.saves_only = saves_only = bool(getattr(args, "saves", False))
    # A run that skips nothing must not leave the previous run's lines here.
    _reset_log(_looked_at_path(ctx))
    before = free_gb(ctx.home)
    saves_ran = False
    oc_line = ""
    if saves_only:
        drop_saves(ctx, ctx.mode == "apply")
        saves_ran = True
    else:
        # First: it waited over an hour behind the folder walks while the db grew (2026-12-23).
        oc_line = opencode_trim(ctx, getattr(args, "opencode", OPENCODE_RULES) or ())
        for rule in rules:
            run_rule(ctx, rule)
        if ctx.mode == "apply":
            prune_worktrees(ctx)
            uv_prune(ctx)
            compress_audit(ctx)
        if (ctx.mode == "apply" and ctx.trigger == "run"
                and not (getattr(args, "rules", "") or "").strip()):
            drop_saves(ctx, True)
            saves_ran = True
    after = free_gb(ctx.home)

    total_bytes = sum(ctx.bytes.values())
    n_delete = sum(c.get("delete", 0) for c in ctx.counts.values())
    n_report = sum(c.get("report", 0) for c in ctx.counts.values())
    store_mb = save_store_mb(ctx)
    summary = {"run": ctx.run_id, "mode": ctx.mode, "trigger": ctx.trigger,
               "free_gb_before": round(before, 2),
               "free_gb_after": round(after, 2), "targets": n_delete, "kept_git": ctx.kept_git,
               "kept_documents": ctx.kept_documents,
               "unsaved": ctx.unsaved, "save_store_mb": store_mb, "save_store_down": ctx.store_down,
               "save_store_waiting": ctx.store_waiting, "bytes": total_bytes, "errors": ctx.errors,
               "rules": ctx.counts,
               "report_only_targets": n_report, "report_only_bytes": ctx.report_bytes,
               "shared_bytes_not_freed": ctx.shared_bytes, "opencode": oc_line,
               "saves": getattr(ctx, "saves", {})}
    cause = ""
    if ctx.trigger == "floor":
        # ASK-7790: a low disk opens no ticket, so this line is where its cause is read.
        cause = "low-disk run starts under %g GB, fleet stops at %g GB; %s" % (
            low_disk_gb(args.floor_gb), args.floor_gb, memory_cause())
        summary["low_disk"] = cause
    _append_json(ctx.log_path, {"ts": _iso(time.time()), "summary": summary})
    tail = "; " + cause if cause else ""
    if store_mb:
        tail += "; salvage store holds %.1f MB" % store_mb
    if ctx.errors:
        tail += "; %d delete errors" % ctx.errors
    if ctx.kept_git:
        tail += _summary_kept(ctx, "kept for git", ctx.kept_git)
    if ctx.kept_documents:
        tail += _summary_kept(ctx, "kept for documents", ctx.kept_documents)
    if ctx.store_down:
        tail += "; the save store cannot be written, so %d folders wait for a run that can: %s" % (
            ctx.store_waiting, ctx.store_down)
    if ctx.unsaved:
        tail += _summary_kept(ctx, "not saved, so kept", ctx.unsaved)

    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        verb = "deleted" if ctx.mode == "apply" else "would delete"
        print("disk-janitor %s run %s (%s): %s %d targets, %.2f GB of real disk; free %.1f -> %.1f GB%s" % (
            ctx.mode, ctx.run_id, ctx.trigger, verb, n_delete, total_bytes / GB, before, after, tail))
        for name in sorted(ctx.counts):
            c = ctx.counts[name]
            extra = ""
            if name in ctx.report_bytes:
                extra = "  (report-only: would free %.2f GB)" % (ctx.report_bytes[name] / GB)
            print("  %-26s %s  %.2f GB%s" % (name, " ".join("%s=%d" % kv for kv in sorted(c.items())),
                                            ctx.bytes.get(name, 0) / GB, extra))
        if oc_line:
            print("  " + oc_line)
        if saves_ran:
            shown = ("elsewhere", "temp", "kept") if saves_only and ctx.mode == "apply" else ()
            cases = tuple(case for case in SAVE_CASES if case in ctx.saves or case in shown)
            for case in cases:
                line = ctx.saves.get(case, {"saves": 0, "mb": 0.0})
                print("  saves %-20s %d saves, %.1f MB" % (
                    case, line["saves"], line["mb"]))
            if not cases:
                print("  saves: none")
        if ctx.shared_bytes:
            print("  shared with an app (APFS clone, not counted as freed): %.2f GB du" % (
                sum(ctx.shared_bytes.values()) / GB))
        if n_report:
            print("  report-only: %d targets, %.2f GB not deleted; switch is off in %s" % (
                n_report, sum(ctx.report_bytes.values()) / GB, ctx.config_path))
        if ctx.mode != "apply":
            for rname, path, nb in sorted(ctx.targets, key=lambda t: -t[2])[:10]:
                print("  %8.2f GB  %-22s %s" % (nb / GB, rname, path))

    if ctx.mode == "apply":
        # A run of the saves alone took no junk rule, so it cannot say they are exhausted.
        hard = not saves_only and hard_floor(ctx, after, os.path.basename(_looked_at_path(ctx)))
        # Every apply run: a clean one is what forgets a path that has gone.
        told = alert_delete_errors(ctx)
        if (not ctx.errors and not hard and not saves_only and ctx.trigger == "run"
                and 0 <= after < args.floor_gb):
            # The floor job runs hourly while under FLOOR_GB; this line stays the
            # daily run's, or it would repeat every hour. A log line, not a ticket
            # (ASK-7790 ruling): the 2026-12-21 low disk was swap, not junk.
            line = exhausted_message(after, args.floor_gb, ctx.home) + "; " + memory_cause()
            ctx.log("floor", "", "exhausted", reason=line)
            print(line)
        # Not 1 for an error Sana has: launchd-health-check.py files its own ticket on
        # exit 1, a second one for the same failure (ASK-7790).
        return 0 if told else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
