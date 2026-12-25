#!/usr/bin/env python3
"""Auto-commit hook - groups changed files by area and creates organized commits.

Runs on Stop (async). Creates one commit per area with conventional commit messages.
Never pushes the checked-out branch. On the skeleton's default branch it does not
commit at all: content it owns is landed through a separate worktree branch and PR
(ASK-7918). Skips if no uncommitted changes. At the end it hands session notes to
notes-publish.py, which copies them onto origin's notes-only `kipi/notes` branch
(ASK-2190; non-fatal, bounded by a timeout).
"""
import calendar
import hashlib
import json
import re
import shutil
import subprocess
import sys
import os
import tempfile
import time
from collections import defaultdict

PROJ_DIR = os.environ.get("CLAUDE_PROJECT_DIR", ".")

RCA_PREFIX = "q-system/output/rca/"

# Map file paths to commit areas
AREA_MAP = [
    ("q-system/canonical/",           "content",  "update canonical files"),
    ("q-system/my-project/",          "content",  "update project state"),
    ("q-system/marketing/",           "content",  "update marketing content"),
    ("q-system/memory/",              "chore",    "update session memory"),
    # Append-only ledgers the system writes for itself (spillover, gates,
    # findings). ASK-605: these were unclassified, so cole-gtm's dirty
    # .prd-os/spillover.jsonl blocked its sync with no path out -- the updater
    # would not take it and no rule said who should.
    (".prd-os/",                      "chore",    "update prd-os ledgers"),
    # skip - gitignored. That claim is now TESTED against `git check-ignore`
    # rather than trusted: it used to be FALSE for any extension the .gitignore
    # did not list (*.md was not listed), and such a file is never committed,
    # never ignored and never even reported, so it blocks the fleet sync
    # invisibly. cole-gtm sat stuck on two of them.
    # RCAs are the record, not exhaust, and .gitignore re-includes them. Without
    # this row the prefix below dropped them before classify: un-ignored, never
    # committed, never reported (PR #511 review). Must stay above the output row.
    (RCA_PREFIX,                      "content",  "add RCAs"),
    ("q-system/output/",              None,       None),
    ("q-system/hooks/",               "chore",    "update hooks"),
    ("q-system/.q-system/agent-pipeline/", "feat", "update agent pipeline"),
    ("q-system/.q-system/",           "chore",    "update system infrastructure"),
    ("plugins/",                      "feat",     "update plugins"),
    (".claude/rules/",                "chore",    "update rules"),
    (".claude/agents/",               "chore",    "update agent definitions"),
    (".claude/output-styles/",        "chore",    "update output styles"),
    (".claude/settings",              "chore",    "update settings"),
    # sp-097d2e23. The updater writes a managed never-commit block into every
    # instance's root .gitignore. Every instance HAS one already (70-76 lines)
    # and it is TRACKED, so the writer MODIFIES a tracked file -- measured on a
    # real copy of an instance, where it lands as ` M .gitignore`.
    #
    # (An earlier version of this comment said instances have no root .gitignore
    # at all. That was a misread of a malformed `grep -c` check, corrected the
    # same day by copying a real instance and looking. The fix below was right;
    # the reason written beside it was not, which is worse than no reason --
    # a wrong scar comment is read as coverage, so nobody goes looking.)
    #
    # This classifier answered `unclassified` for .gitignore, which means
    # REPORTED and never committed (ASK-498). So every one of the 22 instances
    # would carry a permanently modified, never-committable tracked file and
    # print the same unclassifiable path on every run, forever.
    #
    # It does NOT block the sync: the dirty-tree guard is scoped to
    # `$prefix/ .claude/ plugins/` (kipi-update.sh ~L2012) and root .gitignore
    # is in none of them. Checked rather than assumed, because the first guess
    # was that this self-blocked the whole fleet.
    #
    # `chore`, so the fleet sync may take it: system exhaust, not authored
    # content. Config, never source, so the executable-source refusal above
    # does not reach it.
    (".gitignore",                    "chore",    "update gitignore"),
    ("sites/",                        "feat",     "update site pages"),
    ("memory/",                       "chore",    "update auto-memory"),
]

# NO FALLBACK. An unclassified path is REPORTED, never committed (2026-08-07, ASK-498).
#
# This used to be `("chore", "update project files")`, so every path not named in
# AREA_MAP above -- an instance's own source tree, its tests, its config -- was swept
# into one unattended commit with a generic subject and no issue id.
#
# Measured cost in a single session on the consulting instance: three sweeps
# (d96e621, 7a252f4, f0a3183) carried real feature work onto `main` under
# "chore: update project files". Two of them also RACED the agent writing the files:
# a `git add` of new files reported success and staged nothing, because the hook had
# already committed them a moment earlier, and the agent's own commit then silently
# contained only half its change.
#
# The hook's purpose is a safety net for GENERATED STATE -- canonical files, session
# memory, marketing content -- that nobody would otherwise commit. Source code is the
# opposite case: it is exactly what an agent commits deliberately, with a real message
# and a Linear id. Sweeping it is not a safety net, it is a second writer to the same
# branch.
#
# Uncommitted is not lost: the files are on disk. What is removed here is an
# unattended commit nobody asked for. `report_skipped` makes the remainder loud
# rather than silent, so the safety net becomes a NOTICE for source code and stays a
# COMMIT for the generated state it was built for.


def run(cmd, **kwargs):
    return subprocess.run(
        cmd, capture_output=True, text=True, cwd=PROJ_DIR, **kwargs
    )


def get_changed_files():
    """Get all uncommitted files (staged + unstaged + untracked)."""
    # -z, because without it git C-quotes a non-ASCII or spaced path and the quoted
    # string matches no pathspec: such a file was never committable, only a silent
    # `skipped:` line, which ASK-2824 turned into a page (PR #547 review, finding 3).
    # Staged and unstaged
    r = run(["git", "diff", "--name-only", "-z", "HEAD"])
    files = set(r.stdout.split("\0"))

    # Untracked
    r = run(["git", "ls-files", "--others", "--exclude-standard", "-z"])
    files.update(r.stdout.split("\0"))

    # THE `--cached` READ IS GONE AS REDUNDANCY, FOR THE SHAPE THAT MOTIVATED IT.
    #
    # MEASURED 2026-09-06 before removing it, because the obvious story was wrong.
    # It was believed to be the line that swept another session's staged work into
    # this hook's commit (sp-78728ff1). It is not. `git diff --name-only HEAD` on the
    # line above ALREADY reports a staged-but-uncommitted new file: in a scratch repo,
    # `git add b` on a new file makes `git diff --name-only HEAD` print `b`. That is
    # sp-78728ff1's shape, so deleting this line fixes nothing.
    #
    # IT IS NOT UNIVERSALLY REDUNDANT, and the first draft of this comment claimed it
    # was ("added nothing any other probe missed"). Re-measured 2026-09-07 across six
    # staging shapes: `--cached` names two paths that `diff --name-only HEAD` and
    # `ls-files --others` both miss -- a file staged and then DELETED from the
    # worktree, and a file staged and then edited back to its HEAD content.
    #
    # Removing it is still right, and that reason is measured too, not reasoned:
    # commit_group runs a PATHSPEC commit, and `git commit -m x -- <path>` in BOTH of
    # those shapes exits 1 with "nothing to commit" and writes no commit. (The first
    # guess written here was that the delete shape would commit a DELETION of another
    # writer's staged file. It does not; the staged entry survives untouched.) So the
    # two extra paths only ever bought a spurious `skipped:` line. What this removal
    # gets is a narrower changed-file set, not a bug fix. Do not re-add it expecting
    # one, and do not cite it as coverage for sp-78728ff1.
    #
    # sp-78728ff1 IS THEREFORE STILL OPEN and needs a different fix than deleting a
    # line. Git cannot tell WHO staged a path, so the only honest lever is to treat
    # "staged" as "a writer has claimed this" and skip it, reporting it as skipped.
    # That trades away part of the safety net (work staged at session death would no
    # longer be committed for you) and is a deliberate design call, not a cleanup.

    # Filter out empty strings and gitignored patterns
    return {f for f in files if f and (f.startswith(RCA_PREFIX) or not f.startswith("q-system/output/"))}


# AREA_MAP's prefixes all start `q-system/`, which is the SKELETON. In an INSTANCE the
# real content lives one segment over -- q-consult/canonical, q-consult/my-project and
# so on -- so none of it matched any row. Measured on the consulting instance: 1047 of
# 2099 tracked files unclassified, including my-project (the system of record) and
# marketing. Removing the fallback without this would have disabled the safety net for
# exactly the generated state it exists to protect (adversarial review finding-2).
#
# Matched against the path with its FIRST segment stripped, so one row covers every
# instance without reading a registry. Source trees (pipeline/, email-watch/) are
# deliberately absent: code is what an agent commits deliberately, and sweeping it is
# the defect this whole change removes.
INSTANCE_AREAS = [
    ("canonical/",   "content", "update canonical files"),
    ("my-project/",  "content", "update project state"),
    ("marketing/",   "content", "update marketing content"),
    ("memory/",      "chore",   "update session memory"),
    ("output/",      None,      None),   # generated churn; never committed
]


SKIP_DECLARED = "declared-skip"       # matched AREA_MAP with commit_type None
SKIP_UNCLASSIFIED = "unclassified"    # matched nothing: never auto-committed


# Checked BEFORE any prefix match. A prefix is a blunt instrument: `.prd-os/`
# is mostly machine-written ledgers, but it also holds authored issue specs, and
# every resolve drops a `.lock` beside the ledger it is writing.
NEVER_AUTO_COMMIT = (
    ".lock",                 # sp-a21cb27c: ephemeral, and sweeping it is a race
)
NEVER_AUTO_COMMIT_DIRS = (
    ".prd-os/issues/",       # issue SPECS are authored, not exhaust
    ".prd-os/findings/",     # review findings are authored
)

# Executable source, in ANY area. See the note in `classify`: the AREA_MAP rows
# `plugins/` and `q-system/.q-system/` are named for directories that happen to
# contain Python, so code was still being swept under a generic subject with no
# Linear id after ASK-498 supposedly ended that. Extension is the durable axis --
# a new code directory appears far more often than a new language does.
SOURCE_EXTENSIONS = (
    ".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
)


def classify(filepath):
    """(type, message) for an auto-committable file, else a SKIP_* reason string.

    Returns a STRING rather than None for both skip cases so the caller can tell
    "deliberately ignored" (q-system/output, gitignored) from "nobody classified
    this" (an instance's source tree). The second one is the whole point: it is
    reported to the operator instead of being swept.
    """
    if filepath.endswith(NEVER_AUTO_COMMIT) or \
            filepath.startswith(NEVER_AUTO_COMMIT_DIRS):
        return SKIP_UNCLASSIFIED
    # EXECUTABLE SOURCE IS NEVER SWEPT, whatever area it lands in (2026-08-13).
    #
    # ASK-498 removed the generic fallback and this file's own comment says source
    # trees are "deliberately absent: code is what an agent commits deliberately".
    # Two AREA_MAP rows still contradicted that, because they are named for
    # DIRECTORIES that happen to contain code: `plugins/` (the kipi-core plugin,
    # which is a Python package) and `q-system/.q-system/` (which holds scripts/).
    #
    # Measured 2026-08-13 on this instance, in one session: `test_length_axis.py`
    # was committed as "feat: update plugins" and `voice-dna-loader.py` as "chore:
    # update system infrastructure", both while the agent was still working on them
    # and before it could write a real message with a Linear id. That is the same
    # race and the same generic-subject outcome ASK-498 was opened to end; the fix
    # was scoped by directory when the real axis is WHAT THE FILE IS.
    #
    # Extension, not directory, because a new code directory is added far more often
    # than a new language is.
    if filepath.endswith(SOURCE_EXTENSIONS):
        return SKIP_UNCLASSIFIED
    for prefix, commit_type, msg in AREA_MAP:
        if filepath.startswith(prefix):
            if commit_type is None:
                return SKIP_DECLARED
            return (commit_type, msg)
    if "/" in filepath:
        tail = filepath.split("/", 1)[1]
        for prefix, commit_type, msg in INSTANCE_AREAS:
            if tail.startswith(prefix):
                if commit_type is None:
                    return SKIP_DECLARED
                return (commit_type, msg)
    return SKIP_UNCLASSIFIED


# Commit types that are the SYSTEM's own exhaust rather than the founder's
# writing. "chore" is session memory and system infrastructure; "content" and
# "feat" are canonical, my-project, marketing and plugins, all founder-authored.
SYSTEM_STATE_TYPES = frozenset(("chore",))


def system_state_paths(paths, held=None):
    """Subset of paths safe for the FLEET SYNC to commit unattended.

    why (ASK-605): kipi-update.sh carried its own three-entry
    SYSTEM_OWNED_PATHS list meaning exactly what classify() already means, and
    the two disagreed. `q-system/memory/open-loops.json` is written by a
    background heartbeat, is `chore` here, was absent there -- and on
    2026-08-10 it alone left 4 of 7 instances permanently unsyncable. One
    concept, one list, and this is the list.

    Deliberately NARROWER than classify(). The Stop hook may commit content in
    an active session where the founder is present; a fleet-wide sweep across
    every instance at once is a different blast radius, and half-finished
    canonical edits are not the updater's to take.
    """
    # The updater pipes `git status` from the instance it is in, so its losses are
    # read there, not in CLAUDE_PROJECT_DIR (ASK-4386: "in any mode").
    if held is None:
        held = held_claude_paths(paths, os.getcwd())
    return [p for p in paths
            if isinstance(classify(p), tuple)
            and classify(p)[0] in SYSTEM_STATE_TYPES
            and p not in held]


# --- ASK-4386: an unattended committer never commits a .claude/ deletion --------
#
# THE SCAR (2026-11-10). rule_gate's baseline defect (ASK-4283) deleted tracked
# rule files in two unattended worker trees. Both agents left the deletions
# UNSTAGED on purpose. The `.claude/rules/` row above staged and committed them
# anyway: 70163e63 on kipi-system sana/ask-4309 (13 files, -613) and f31929ab on
# [client] sana/case-051-session (-533), after which a whole case session ran
# without q-investigation.md and evidence-capture-protocol.md. Losing lines under
# .claude/ removes enforcement, so no unattended committer decides it: the path
# stays dirty, a path someone staged stays staged, and the agent commits it under
# an issue id (apply-claude-changes.sh writes the tree, the agent commits). Pure
# additions still commit. Prefer refusing to commit over committing a deletion.
CLAUDE_DIR = ".claude/"


def is_claude_path(path):
    return path.startswith(CLAUDE_DIR) or ("/" + CLAUDE_DIR) in path


def claude_losses(paths, cwd=None):
    """The .claude/ paths among `paths` whose change against HEAD drops any line.

    Read-only: one `git diff --numstat HEAD`, which sees staged and unstaged work.
    A path gone from disk is a deletion even where numstat shows 0/0 (an empty
    file). A binary diff ("-") cannot prove nothing was lost, so it is held. If
    the diff itself fails, every .claude/ path is held: a loss cannot be ruled out.
    """
    cwd = cwd or PROJ_DIR
    claude = [p for p in paths if is_claude_path(p)]
    if not claude:
        return set()
    held = {p for p in claude if not os.path.lexists(os.path.join(cwd, p))}
    if subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=cwd,
                      capture_output=True, text=True).returncode != 0:
        return held  # unborn branch: nothing committed can be lost
    r = subprocess.run(["git", "diff", "--numstat", "-z", "--no-renames", "HEAD",
                        "--"] + claude, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        return set(claude)
    for rec in r.stdout.split("\0"):
        parts = rec.split("\t", 2)
        if len(parts) == 3 and parts[1] != "0":
            held.add(parts[2])
    return held


def held_claude_paths(paths, cwd=None):
    """claude_losses, plus every .claude/ path absent from HEAD once any loss is held.

    why (PR #738 round 1, major): numstat runs --no-renames, so a rename reads as a
    delete plus an add. The delete was held, the add committed, and HEAD carried
    both names, which kipi update then fans out. A move with edits, or a section
    split into a new file, has the same two halves at any similarity, so "new
    beside a held loss" is the test, not git's rename score. A pure addition with
    no loss still commits.
    """
    cwd = cwd or PROJ_DIR
    held = claude_losses(paths, cwd)
    new = [p for p in paths if is_claude_path(p) and p not in held]
    if not held or not new:
        return held
    r = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", "HEAD", "--"]
                       + new, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        return held | set(new)  # cannot tell new from old: hold
    in_head = set(r.stdout.split("\0"))
    return held | {p for p in new if p not in in_head}


def hold_claude_losses(groups):
    """Drop every held .claude/ path (held_claude_paths) from the commit groups."""
    paths = [p for ps in groups.values() for p in ps]
    # get_changed_files reads `git diff HEAD` with rename detection, which lists a
    # staged rename by its NEW name only, so the held delete half was invisible
    # here and the add half committed alone (PR #738 round 2 reproducer).
    r = run(["git", "diff", "--name-only", "-z", "--no-renames", "HEAD"])
    paths += [p for p in r.stdout.split("\0")
              if p and is_claude_path(p) and p not in paths]
    held = held_claude_paths(paths)
    if not held:
        return groups
    # THE STOP HOOK'S EXIT for a held loss (PR #738 round 2, major). Holding the
    # commit used to be the whole fix, which left a deleted rule file MISSING from
    # the worktree: the next session there ran without that rule and no named
    # consumer put it back. only_absent=True restores exactly the paths that are
    # gone from disk, which can hold no work. A path still on disk keeps whatever a
    # live session put there and is only reported, never reverted.
    restore_held_claude(held, PROJ_DIR, only_absent=True)
    kept = {}
    for key, paths in groups.items():
        keep = [p for p in paths if p not in held]
        if keep:
            kept[key] = keep
    print(f"auto-commit: held {len(held)} .claude/ path(s) that drop lines or are "
          "new beside one that does, left uncommitted; a hook never commits a "
          ".claude/ deletion (ASK-4386): " + ", ".join(sorted(held)))
    return kept


HELD_DIR_ENV = "KIPI_AUTOCOMMIT_HELD_DIR"


def restore_held_claude(held, cwd, only_absent=False):
    """Put held .claude/ paths back to HEAD. THE EXIT for a held loss, both modes.

    THE CONTRACT, in one sentence, because the last two review rounds were spent
    discovering it one caller at a time: an unattended committer never COMMITS a
    .claude/ loss and never LEAVES one that holds no work; HEAD is the truth, an
    overwritten working copy is kept, and a restore that could cost content is
    filed for Sana.

    The discriminator is whether the working copy holds anything, not which caller
    is asking (q-system/lessons/scoping-guards-to-the-hazardous-operation.md: scope
    the guard to the hazard, not to the context it was found in).

      | mode            | absent from disk        | on disk, lines dropped          |
      | Stop hook       | restore: nothing to lose | leave dirty + print; a session  |
      | (only_absent)   |                          | is live in the tree to read it  |
      | --system-state  | restore                  | restore, keep a copy, file one  |
      |                 |                          | ticket for Sana                 |

    why only_absent for the Stop hook (PR #738 round 2, major): holding the commit
    left the deleted rule file MISSING from the worktree, so the next session there
    ran without that rule and no named consumer put it back. A path absent from
    disk cannot hold an agent's work in progress, so HEAD goes back over it losing
    nothing. A path still on disk is someone's content and is never reverted while
    a session is live, which is the negative self-test.

    why the full restore under --system-state (PR #738 round 1, blocking major):
    a held loss left dirty stays inside kipi-update.sh's own guard
    (`git diff -- .claude/`), so the updater abandoned that instance on every run,
    and nothing else may touch an instance's main checkout. A dry run reaches here
    too, but it runs in the updater's disposable model, never the live instance.

    Lossless: a working copy the checkout would overwrite is copied out first, and
    if any copy fails nothing is restored. A held path new to HEAD is only
    unstaged, never removed from disk; the guard reads tracked changes only.
    Scope stays what this change withholds (`.claude/state/` exhaust is not system
    state, so it is never reverted). Returns the restored paths.
    """
    held = sorted(p for p in held if isinstance(classify(p), tuple)
                  and classify(p)[0] in SYSTEM_STATE_TYPES)
    if only_absent:
        held = [p for p in held if not os.path.lexists(os.path.join(cwd, p))]
    if not held:
        return []
    r = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", "HEAD", "--"]
                       + held, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"auto-commit: cannot read HEAD; {len(held)} held .claude/ path(s) "
              "left as they are", file=sys.stderr)
        return []
    in_head = [p for p in held if p in set(r.stdout.split("\0"))]
    base = os.environ.get(HELD_DIR_ENV) or os.path.join(
        os.path.expanduser("~"), ".local", "state", "kipi", "auto-commit-held-claude")
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-{os.getpid()}"
    copy_dir = os.path.join(base, stamp)
    # copies_kept IS the "could this have cost content" test, and it is the same
    # fact the copy loop already computes: a path on disk is content the checkout
    # overwrites. page_claude_restore keys off it so the alert cannot drift from
    # the backup.
    copies_kept = []
    try:
        for p in in_head:
            src = os.path.join(cwd, p)
            if os.path.lexists(src):
                dst = os.path.join(copy_dir, p)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst, follow_symlinks=False)
                copies_kept.append(p)
    except OSError as e:
        print(f"auto-commit: could not keep a copy ({e}); nothing restored",
              file=sys.stderr)
        return []
    # Index first, then the tree: a failed checkout leaves an unstaged change, which
    # the guard still sees, never a staged one the updater's commit could take.
    steps = [["git", "reset", "-q", "HEAD", "--"] + held]
    if in_head:
        steps.append(["git", "checkout", "HEAD", "--"] + in_head)
    for cmd in steps:
        rr = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
        if rr.returncode != 0:
            print(f"auto-commit: restore step failed ({rr.stderr.strip()[:200]})",
                  file=sys.stderr)
            return []
    row = {"ts": stamp, "repo": os.path.abspath(cwd), "restored": in_head,
           "unstaged_new": [p for p in held if p not in in_head],
           "copies": copy_dir if os.path.isdir(copy_dir) else None,
           "why": "ASK-4386: an unattended .claude/ loss is restored from HEAD, "
                  "never committed"}
    try:
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "restored.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError as e:
        print(f"auto-commit: restored, but the ledger row failed ({e})", file=sys.stderr)
    # A STAGED DELETION IS UNDONE HERE TOO, so say so and name the route (ASK-4883,
    # PR #809 review major): the reset reverted an agent's staged .claude/ removal
    # and the next commit claimed a retirement that never happened. Not
    # apply-claude-changes.sh: it has no delete op and refuses one by design
    # (PR #1126 review r1, minor), so naming it sent the reader to a dead end.
    print(f"auto-commit: restored {len(in_head)} held .claude/ path(s) from HEAD "
          f"(ASK-4386): {', '.join(in_head)}. A .claude/ deletion is not taken "
          "unattended: commit it on a branch and open a PR, which "
          "q-system/.q-system/scripts/pr-review-agent.sh reviews",
          file=sys.stderr)
    # NAME THE CONSUMER. This print is the only notice the old cut had, and BOTH
    # --system-state call sites redirect it away: kipi-update.sh:2940 and :3133
    # pipe this script with `2>/dev/null`. restored.jsonl is read by nothing. So a
    # restore that reverted a live instance's content was silent at every exit
    # (PR #738 round 2, major; ~/.claude/rules/no-idle-escalate-to-sana.md: "there
    # is no someone"). kipi-update.sh is outside this issue's allowed files, so the
    # notice leaves here by the fleet's own alert path instead.
    if copies_kept:
        page_claude_restore(len(copies_kept), cwd, base)
    return in_head


def run_pager(notify, msg, project_dir=None):
    """Run the alert script with the project label and cwd stated, not inferred.

    ONE source for the project name (ASK-604, re-landed ASK-6375). Every message
    body here names basename(abspath(<dir>)); the "[label]" prefix slack-notify.sh
    adds must name the same thing. Without KIPI_NOTIFY_LABEL the prefix fell to an
    inherited KIPI_INSTANCE_NAME (a ticket read "[client_b]" about consulting's
    files) or to the agent's ambient cwd, and PROJ_DIR defaults to "." so
    basename gave "[/]": 22 live alert tickets carried that label.

    cwd matters past the label: slack-notify.sh derives KIPI_ALERT_REPO_PATH, the
    Linear routing rung, from `git rev-parse` in its cwd. A missing directory
    drops cwd rather than raising, because two callers do not catch OSError and a
    Stop hook must not crash on its own alert.
    """
    where = os.path.abspath(project_dir or PROJ_DIR)
    env = dict(os.environ,
               KIPI_NOTIFY_LABEL=os.path.basename(where) or "unknown-project")
    cwd = where if os.path.isdir(where) else None
    return subprocess.run(["bash", notify, msg], capture_output=True, text=True,
                          timeout=60, cwd=cwd, env=env)


def page_claude_restore(count, cwd, base):
    """File ONE ticket for Sana per restore event that could have cost content.

    Not one per path, and the path list is NOT in the message. alert-to-linear.py
    dedupes by alert SHAPE, and the 2026-08-10 flood that moved this sink off Slack
    was 51 auto-commit messages naming a file set that changed every turn. A stable
    shape plus a count is what makes this one ticket with a counter rather than a
    queue nobody can clear.

    A restore of a path ABSENT from disk never reaches here: it overwrites nothing,
    so there is no loss to report and no ticket to open.
    """
    notify = os.environ.get("KIPI_AUTOCOMMIT_NOTIFY") or os.path.join(
        PROJ_DIR, "q-system", ".q-system", "scripts", "slack-notify.sh")
    if not os.path.isfile(notify):
        print(f"auto-commit: no pager at {notify}; this restore reached the log only",
              file=sys.stderr)
        return False
    where = os.path.basename(os.path.abspath(cwd))
    msg = (f"auto-commit restored {count} .claude/ path(s) from HEAD in {where} "
           f"before the skeleton sync (ASK-4386): an unattended .claude/ loss is "
           f"never committed and never left dirty in a tree the updater syncs. The "
           f"overwritten working copies are kept; see restored.jsonl under {base}.")
    try:
        r = run_pager(notify, msg, cwd)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"auto-commit: restore pager failed ({e})", file=sys.stderr)
        return False
    if r.returncode != 0:
        print(f"auto-commit: restore pager failed rc={r.returncode}", file=sys.stderr)
        return False
    return True


# The commit-msg gate owns "which issue does this branch name" (ASK-4386). Asking
# it, instead of a second regex here, keeps one parser; a tree without the gate
# falls back to the declared bypass, which no gate there refuses either.
GATE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                           ".q-system", "scripts", "linear-issue-ref-check.py")
_BRANCH_ISSUE = {}


def branch_issue():
    if "v" not in _BRANCH_ISSUE:
        issue = None
        if os.path.isfile(GATE_SCRIPT):
            r = run([sys.executable, GATE_SCRIPT, "--branch-issue"])
            if r.returncode == 0:
                issue = r.stdout.strip() or None
        _BRANCH_ISSUE["v"] = issue
    return _BRANCH_ISSUE["v"]


def group_files(files):
    """(groups, unclassified). Only classified files are ever committed."""
    groups = defaultdict(list)
    unclassified = []
    for f in sorted(files):
        result = classify(f)
        if result == SKIP_UNCLASSIFIED:
            unclassified.append(f)
            continue
        if result == SKIP_DECLARED:
            continue
        groups[result].append(f)
    return groups, unclassified


def sparse_checkout_active():
    """True when this checkout has a live sparse-checkout definition.

    A sparse checkout normally marks its absent files skip-worktree, so git does
    not report them as deleted. A routine update that rebuilds the index with
    `read-tree HEAD` drops those bits; the pattern file and core.sparseCheckout
    are then the only remaining record that the missing files are hidden, not
    deleted.
    """
    patterns = run(["git", "rev-parse", "--git-path", "info/sparse-checkout"])
    if patterns.returncode != 0 or not patterns.stdout.strip():
        return False
    path = patterns.stdout.strip()
    if not os.path.isabs(path):
        path = os.path.join(PROJ_DIR, path)
    if not os.path.isfile(path):
        return False
    enabled = run(["git", "config", "--bool", "core.sparseCheckout"])
    return enabled.returncode == 0 and enabled.stdout.strip().lower() == "true"


def hold_sparse_deletions(groups):
    """Drop absent paths from the commit groups while sparse checkout is live.

    Once the index has lost its skip-worktree bits, only the sparse rules still tell a
    hidden file from a deleted one. An absent path the rules keep on disk was deleted, so
    it goes on to the checks every deletion gets (ASK-1515). Any other absent path stays at
    HEAD and the run says so. Real edits beside those paths still commit. A git without
    check-rules names nothing, so every absent path is held.
    """
    if not sparse_checkout_active():
        return groups, []
    absent = {p for paths in groups.values() for p in paths
              if not os.path.lexists(os.path.join(PROJ_DIR, p))}
    deleted = set(run(["git", "sparse-checkout", "check-rules", "-z"],
                      input="\0".join(absent)).stdout.split("\0")) if absent else set()
    held = []
    for key in list(groups):
        kept = []
        for path in groups[key]:
            if path in deleted or path not in absent:
                kept.append(path)
            else:
                held.append(path)
        if kept:
            groups[key] = kept
        else:
            del groups[key]
    return groups, sorted(held)


def report_sparse_held(held):
    if not held:
        return
    print(f"auto-commit: sparse checkout hides {len(held)} tracked path(s); "
          "their absence is not a deletion, so none are committed:")
    for path in held[:20]:
        print(f"  - {path}")
    if len(held) > 20:
        print(f"  - ... and {len(held) - 20} more")


def report_unclassified_on_skeleton(unclassified):
    """Unclassified files on the skeleton's main belong to no auto-commit area.

    They are human work: leave them dirty, and report them on the existing
    ASK-5583 instead of the old hold alert (ASK-7918).
    """
    if unclassified and on_skeleton_default_branch():
        report_unlandable(sorted(unclassified),
                          "unclassified path; auto-commit does not own it")


def report_skipped(unclassified):
    """Say out loud what was left uncommitted, and why.

    TRANSCRIPT ONLY. This function does NOT alert. (The one paging path in this
    file is page_refusal, ASK-1515: a refused mass deletion is an EVENT that
    pages once, not a continuously-true condition.) Founder-directed 2026-08-10 after
    reading #general: 51 of 100 messages in one 4.5-hour window were this
    notification, and the four security reverts and one dead job posted into the
    same window were unreadable underneath them.

    An earlier round (ASK-603) tried to fix that with a throttle -- speak on a
    CHANGED file set, otherwise stay quiet for 12h. It did not work, and the
    reason is structural rather than a tuning miss: during active work the file
    set changes on nearly every turn, so the digest changes on nearly every turn,
    so the throttle passes. The condition being reported (files are uncommitted
    right now) is TRUE almost continuously while someone is working, and a
    continuously-true condition is not an event. No throttle value fixes that;
    only not alerting does.

    The information is not lost. It prints below, which is where the operator or
    the next session reads it. Anything here that genuinely needs a human is
    caught by the commit gates, not by a Stop-hook ping.
    """
    if not unclassified:
        return
    print(f"auto-commit: {len(unclassified)} file(s) NOT committed "
          f"(unclassified path, commit these yourself with a real message + issue id):")
    for f in unclassified[:20]:
        print(f"  - {f}")
    if len(unclassified) > 20:
        print(f"  - ... and {len(unclassified) - 20} more")


def staged_linecounts(files):
    """{path: (adds, dels) | None} for the STAGED diff, plus the totals.

    `None` means git reported no line counts for that path (a binary file).
    A path absent from the mapping means the diff could not be attributed, and
    the caller degrades to a bare path rather than guessing.

    THE SCAR (2026-08-16, commit 80b82f84). An unattended Stop-hook commit read
    `chore: update system infrastructure` over the body line
    `- q-system/.q-system/capability-manifest.json`. That message was not
    missing the path -- the path was right there. What it could not say is that
    the change was FIVE DELETED LINES and nothing else, so a silent revert of a
    real capability-manifest entry looked byte-for-byte like an ordinary
    update. It cost a second session a manual diff to find. Direction and
    magnitude are the half a path cannot carry, so they are read from git here
    rather than described by the hook.

    Read AFTER staging and scoped to the same pathspec the commit uses, so the
    counts describe exactly what this commit will contain -- not the worktree,
    which a concurrent session may have moved on.
    """
    per_path = {}
    adds_total = dels_total = 0
    r = run(["git", "diff", "--cached", "--numstat", "-z", "--"] + files)
    if r.returncode != 0:
        return per_path, 0, 0
    # `-z` and not the plain form: git QUOTES a path containing a space, a
    # newline or a non-ASCII byte in the default output, which would not match
    # the pathspec strings the caller holds. Verified against git directly:
    # a non-rename record is `adds\tdels\tpath\0`.
    for record in r.stdout.split("\0"):
        if not record:
            continue
        parts = record.split("\t")
        if len(parts) != 3:
            # A RENAME emits `adds\tdels\0old\0new\0`, which arrives here as a
            # short record trailed by bare paths. Annotate nothing rather than
            # attribute one file's counts to another file's name.
            continue
        raw_adds, raw_dels, path = parts
        if raw_adds == "-" or raw_dels == "-":
            per_path[path] = None  # binary; git reports no line counts
            continue
        try:
            adds, dels = int(raw_adds), int(raw_dels)
        except ValueError:
            continue
        per_path[path] = (adds, dels)
        adds_total += adds
        dels_total += dels
    return per_path, adds_total, dels_total


def describe_change(path, per_path):
    """One body line for one file: the path, and what happened to it."""
    if path not in per_path:
        return f"- {path}"
    counts = per_path[path]
    if counts is None:
        return f"- {path} (binary)"
    adds, dels = counts
    line = f"- {path} (+{adds}/-{dels})"
    if dels and not adds:
        # The shape that hid commit 80b82f84. A pure deletion is the one change
        # an unattended commit can make that nobody asked for, so it is called
        # out in words -- greppable in `git log`, not inferable from a number a
        # reader has to notice is zero.
        line += "  <-- DELETIONS ONLY"
    return line


def commit_group(commit_type, message, files):
    """Stage files and create a commit. True if it committed.

    A refusal puts the index back exactly as this run found it (ASK-2824). See
    restore_index for the scar.
    """
    before = index_entries(files)
    if before is None:
        # Without the snapshot a refusal could not be undone, so do not stage.
        report_commit_refusal(f"{commit_type}: {message}", files,
                              "could not read the index before staging", "", True)
        return False
    # In a lean tree (lean-tree.sh) git refuses the whole group when one file
    # sits on a hidden path, so the turn's visible work was not committed either
    # (PR 1524, second seat). In a full tree the flag changes nothing.
    r = run(["git", "add", "--sparse", "--"] + files)
    if r.returncode != 0:
        restored, err = restore_index(files, before)
        report_commit_refusal(f"{commit_type}: {message}", files,
                              refusal_reason(r.stderr + r.stdout),
                              r.stderr + r.stdout + err, restored)
        return False

    # Build commit message
    per_path, adds_total, dels_total = staged_linecounts(files)
    # The stat rides in the SUBJECT, not only the body. The 80b82f84 review
    # happened in `git log --oneline`, where a body is invisible; a subject that
    # says "update system infrastructure" for a five-line deletion is not merely
    # uninformative, it is wrong in the one direction that matters.
    header = (f"{commit_type}: {message} "
              f"({len(files)} file(s), +{adds_total}/-{dels_total})")
    body_lines = [describe_change(f, per_path) for f in files[:20]]
    if len(files) > 20:
        body_lines.append(f"- ... and {len(files) - 20} more files")

    # The linear-first commit-msg gate refuses any commit with no issue id.
    # This hook fires unattended on Stop and has no way to know which issue the
    # session belonged to, so it declares itself as a bypass rather than being
    # silently blocked -- which would kill the safety net that makes work
    # survive a context loss or a parallel-session branch switch.
    # Consequence on purpose: every auto-commit on a branch that names no issue
    # shows up in the bypass ledger, so "how much work never reached Linear" is a
    # number, not a guess. On an issue branch it names the issue instead (below),
    # so it is linked work and writes no ledger row.
    body_lines.append("")
    # ASK-4386: on a branch cut for an issue the bypass is refused by the gate,
    # because the issue IS known: three bypass commits on sana/ask-4309 carried a
    # rule deletion no gate inspected. Name the branch's issue instead.
    issue = branch_issue()
    if issue:
        body_lines.append(f"Refs: {issue} (auto-commit safety net, unattended Stop hook)")
    else:
        body_lines.append("[no-issue: auto-commit safety net, unattended Stop hook]")

    full_msg = header + "\n\n" + "\n".join(body_lines)

    # PATHSPEC, not a bare commit (2026-08-07, adversarial review finding-1).
    # `git commit -m` with no pathspec commits the ENTIRE INDEX, so anything an agent
    # had staged and not yet committed was swept in anyway -- while report_skipped
    # printed that it had NOT been committed. A false report is worse than the silence
    # it replaced: it tells the next session the file is still theirs to commit.
    # Reproduced before the fix: the hook printed "NOT committed
    # q-consult/pipeline/repo_links.py" and the commit contained that exact file.
    # kipi-update.sh already fixed this same defect once (its PR #98 note says so);
    # it came back through a different door.
    r = run(["git", "commit", "-m", full_msg, "--"] + files)
    if r.returncode == 0:
        print(f"  committed: {header} ({len(files)} files)")
        return True
    restored, err = restore_index(files, before)
    if restored and ("nothing to commit" in r.stdout + r.stderr
                     or "no changes added to commit" in r.stdout + r.stderr):
        # A writer moved the file back between the listing and the commit. Not a
        # refusal: no gate spoke, and paging on it is noise.
        print(f"  nothing to commit: {header}")
        return True
    report_commit_refusal(header, files, refusal_reason(r.stderr + r.stdout),
                          r.stderr + r.stdout + err, restored)
    return False


# --- ASK-2824: a refused commit leaves the index as it found it -----------------
#
# THE SCAR (running consulting checkout, 2026-10-16 to 10-22). `git add` above stages
# the group, then the pathspec commit is refused. Nothing undid the add, so every
# refused turn end left the group STAGED: 10 state files sat in the index for days and
# blocked follow_main.sh's merge. The refusal printed `r.stderr[:80]`, and the first 80
# characters of a lefthook refusal are its banner box, measured: the reason was never
# in it. The hook is wired async with `2>/dev/null`, so even that line reached nobody.
#
# So a refusal now (1) restores each path's index entry to what it was before this run
# touched it, which also keeps another writer's staged blob intact, (2) writes git's
# full output to a per-checkout log, and (3) pages the fleet alert path once per event.
COMMIT_LOG_NAME = "kipi-auto-commit.log"
COMMIT_LOG_MAX_BYTES = 1_000_000
TRANSIENT_REFUSALS = ("index.lock", "verify.sh: COLLISION")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_BOX = set("─━│┃╭╮╰╯ ")


def index_entries(files):
    """{path: `git ls-files -s` record} for the paths staged now, or None if unreadable."""
    r = run(["git", "ls-files", "-s", "-z", "--"] + files)
    if r.returncode != 0:
        return None
    return {rec.split("\t", 1)[1]: rec for rec in r.stdout.split("\0") if "\t" in rec}


def restore_index(files, before):
    """(ok, error). ok means the index NOW holds `before` for these paths, read back.

    A path absent from `before` was not in the index, so it is removed again (mode 0).
    update-index and not `git restore --staged`: restore resets to HEAD, which would
    drop a blob another writer staged before this run (git cannot say who staged it).

    Read back, never assumed (PR #547 review, finding 1): a `git add` refused on a
    held index.lock stages nothing, and the first version still reported the files as
    "still staged" and paged when its own restore then lost the same lock.
    """
    if index_entries(files) == before:
        return True, ""
    fmt = run(["git", "rev-parse", "--show-object-format"]).stdout.strip()
    null_oid = "0" * (64 if fmt == "sha256" else 40)
    payload = "".join((before.get(p) or f"0 {null_oid}\t{p}") + "\0" for p in files)
    err = ""
    for _ in range(10):
        r = run(["git", "update-index", "-z", "--index-info"], input=payload)
        if r.returncode == 0:
            return True, ""
        err = r.stderr.strip()
        if "index.lock" not in err:
            break
        time.sleep(0.2)  # a peer's `git status` holds the lock for milliseconds
    return index_entries(files) == before, err


def refusal_reason(out):
    """The lines that say WHY: lefthook's failed-command lines, BLOCK, fatal, error."""
    lines = [_ANSI.sub("", ln).strip() for ln in out.splitlines()]
    lines = [ln for ln in lines if ln and not set(ln) <= _BOX]
    why = [ln for ln in lines if "lefthook v" not in ln and ln.startswith(
        ("\U0001F94A", "BLOCK", "fatal:", "error:", "verify.sh: COLLISION"))]
    return "; ".join(why or lines[-3:])[:300] or "(git printed nothing)"


def commit_log_path():
    """<git-dir>/kipi-auto-commit.log: one per checkout, never tracked, never in status."""
    r = run(["git", "rev-parse", "--absolute-git-dir"])
    if r.returncode != 0 or not r.stdout.strip():
        return None
    path = os.path.join(r.stdout.strip(), COMMIT_LOG_NAME)
    try:
        if os.path.getsize(path) > COMMIT_LOG_MAX_BYTES:
            os.replace(path, path + ".1")
    except OSError:
        pass
    return path


def report_commit_refusal(header, files, reason, full_output, restored):
    """Stdout line, full record in the log, one page per event. Never raises."""
    log = commit_log_path()
    state = ("unstaged again, nothing lost" if restored
             else "COULD NOT be unstaged, they are still staged")
    print(f"  REFUSED: {header} - {reason}")
    print(f"  its {len(files)} file(s) are {state}. Full output: {log}")
    if log:
        try:
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(f"=== {time.strftime('%Y-%m-%dT%H:%M:%S%z')} REFUSED {header}\n"
                         f"files: {' '.join(files)}\nindex: {state}\n"
                         f"{_ANSI.sub('', full_output).rstrip()}\n")
        except OSError as e:
            print(f"  could not write {log}: {e}")
    if restored and any(t in full_output for t in TRANSIENT_REFUSALS):
        # Two turn ends racing for index.lock, or verify.sh's EX_TEMPFAIL. Same
        # contract as another_commit_in_flight: nothing is staged, the next turn
        # end retries, and a page per race would be the report_skipped flood.
        print("  a lock collision, not a gate: logged, not paged")
        return
    page_commit_refusal(header.split(" (")[0], reason, restored, log)


def _commit_refusal_marker():
    return os.path.join(_refusal_marker_dir("auto-commit-commit-refusals"),
                        ACTIVE_REFUSAL_MARKER)


def clear_commit_refusal_marker():
    """A turn end that committed everything (or had nothing to commit) ends the event."""
    try:
        os.remove(_commit_refusal_marker())
    except OSError:
        pass


def page_commit_refusal(subject, reason, restored, log):
    """Page Sana's queue ONCE per refusal event, the shape page_refusal uses.

    Its own marker directory: clear_refusal_markers empties the shrink guard's
    directory on every turn with no shrink, which is nearly every turn, so a shared
    marker would page on every refused turn end (the report_skipped scar).
    """
    marker = _commit_refusal_marker()
    if os.path.exists(marker):
        return False
    notify = os.environ.get("KIPI_AUTOCOMMIT_NOTIFY") or os.path.join(
        PROJ_DIR, "q-system", ".q-system", "scripts", "slack-notify.sh")
    if not os.path.isfile(notify):
        print(f"auto-commit: no pager at {notify}; this refusal reached the log only")
        return False
    where = os.path.basename(os.path.abspath(PROJ_DIR))
    tail = ("Its files were unstaged; nothing is lost." if restored else
            "Its files could NOT be unstaged and are still staged.")
    msg = (f"auto-commit could not commit in {where}: '{subject}' was refused: "
           f"{reason[:200]}. {tail} Full output: {log}")
    try:
        r = run_pager(notify, msg)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"auto-commit: pager failed ({e}); will retry next refused turn")
        return False
    if r.returncode != 0:
        print(f"auto-commit: pager failed rc={r.returncode}; will retry next refused turn")
        return False
    os.makedirs(os.path.dirname(marker), exist_ok=True)
    with open(marker, "w", encoding="utf-8") as fh:
        fh.write(f"{subject}\n")
    return True


# --- ASK-1515: an unattended commit may never cement a mass deletion ----------
#
# THE SCAR (2026-09-10 14:44:00-02, running consulting checkout). Something wrote an
# older snapshot of the tree over the working copy without moving HEAD (the HEAD
# reflog shows no checkout, reset or merge between 14:24 and 14:44; every rolled-back
# blob matches a commit from 2026-08-18 or earlier). The next turn end ran this hook,
# and it did its job exactly: eleven commits in two seconds, including
# `content: update canonical files (9 file(s), +4/-581)` and
# `content: update project state (13 file(s), +441/-1701)`. The decision log lost 24
# lines, the CRM working file 494, the ICP working file 177, and four canonical files
# lost 24-52% of their lines. The stat in the subject (commit 80b82f84's fix) made the
# damage READABLE; nothing made it REFUSABLE. The same hook, under its old
# `update project files` fallback, deleted 26 canonical files outright on 2026-04-13.
#
# So: before anything is staged, a net line loss on an instance-declared append-only
# file, or a canonical/ or my-project/ file shrinking past CANONICAL_SHRINK_FRACTION,
# refuses the WHOLE run. The whole run and not the one file, because a tripwire firing means the
# tree itself is suspect: in the 09-10 event a per-file refusal would still have
# committed the three canonical files that lost 10-11% and all of clients.json's -649.
#
# Thresholds are measured, not picked. Over consulting's history (184 commits touching
# canonical/ or the two working logs): net loss on the three append-only logs happened
# in unattended commits exactly once each, the rollback; every deliberate canonical
# shrink under 50% was zero, and the only unattended ones at or above 20% are the
# rollback events. my-project/ was measured separately before joining (PR #426 review,
# which reproduced a my-project-only rollback committing +0/-1029): its unattended
# shrinks at or above 20% and 10 lines are exactly the 09-10 CRM log and a 40% cut of
# current-state.md on 2026-08-08 18:58:23, the same second an unattended commit cut a
# canonical file by 69%. Zero ordinary unattended commits cross it. Net loss, not any deletion: the ICP log's own START HERE count line is
# a +1/-1 edit on every append, and any-deletion would refuse 6 ordinary commits.
APPEND_ONLY_CONFIG = os.path.join(".kipi", "append-only.txt")
ACTIVE_REFUSAL_MARKER = "active"
DIFF_UNREADABLE = "(diff unreadable)"
CANONICAL_SHRINK_FRACTION = 0.20
CANONICAL_SHRINK_MIN_LINES = 10


def load_append_only():
    """The INSTANCE's append-only list, read at call time from its own checkout.

    Instance config and not a skeleton constant: the skeleton is public and ships to
    every instance, and which logs are append-only is each instance's own fact. The
    file sits outside q-system/ and plugins/, the two trees the fleet sync rsyncs
    with --delete, so a `kipi update` cannot erase it. Absent file = empty list, and
    the canonical shrink check still runs.
    """
    try:
        with open(os.path.join(PROJ_DIR, APPEND_ONLY_CONFIG), encoding="utf-8") as fh:
            raw = [ln.strip() for ln in fh
                   if ln.strip() and not ln.lstrip().startswith("#")]
    except OSError:
        return set()
    # Match git's repo-root-relative spelling. A `./` or leading `/` entry used to
    # compare unequal to every path and protect nothing, silently (PR #426 review).
    entries = set()
    for entry in raw:
        while entry.startswith("./"):
            entry = entry[2:]
        entries.add(entry.lstrip("/"))
    for entry in sorted(entries):
        if os.path.exists(os.path.join(PROJ_DIR, entry)):
            continue
        # A log that exists at HEAD but not on disk was DELETED, and the numstat
        # check refuses that loss in this same run. Calling it "NOT guarded" and
        # telling the reader to fix the entry would advise disarming the one
        # guard that is holding (PR #426 review round 3).
        if run(["git", "cat-file", "-e", f"HEAD:{entry}"]).returncode == 0:
            print(f"auto-commit: {entry} (append-only) was deleted from the working "
                  "tree; restore it, the refusal below stands")
        else:
            print(f"auto-commit: {APPEND_ONLY_CONFIG} names {entry}, which matches "
                  "no file here; that log is NOT guarded until the entry is fixed")
    return entries


GUARDED_AREAS = ("canonical/", "my-project/")


def is_guarded_area(path):
    """Same reach as classify(): skeleton q-system/<area>/ and <instance>/<area>/.

    RCAs too (ASK-4883, sp-c6a6c2f6): rca-lint and the RCA index read them, and
    an unattended turn that deleted three of them committed green, because the
    shrink guard covered canonical/ and my-project/ only.
    """
    tail = path.split("/", 1)[1] if "/" in path else ""
    return (path.startswith(GUARDED_AREAS) or tail.startswith(GUARDED_AREAS)
            or path.startswith(RCA_PREFIX))


def _head_lines(path):
    r = run(["git", "cat-file", "-p", f"HEAD:{path}"])
    return r.stdout.count("\n") if r.returncode == 0 else 0


def shrink_refusals(paths):
    """[(path, reason)] for every path this unattended commit must not take.

    Read from the WORKTREE against HEAD, before anything is staged: staging and then
    refusing would leave the shrunk file in the index, where the next bare commit by
    any writer sweeps it in. --no-renames so a moved-away file reads as the deletion
    it is on this path.
    """
    if not paths:
        return []
    # An unborn branch has no HEAD, so nothing committed can be lost. Refusing there
    # reported "would lose lines" for a read failure (PR #426 review).
    if run(["git", "rev-parse", "--verify", "-q", "HEAD"]).returncode != 0:
        return []
    append_only = load_append_only()
    r = run(["git", "diff", "--numstat", "-z", "--no-renames", "HEAD", "--"]
            + list(paths))
    if r.returncode != 0:
        # Fail CLOSED. An unreadable diff is not evidence the tree is safe.
        return [(DIFF_UNREADABLE, "could not read the diff against HEAD: "
                 + r.stderr.strip()[:120])]
    refusals = []
    for record in r.stdout.split("\0"):
        parts = record.split("\t")
        if len(parts) != 3 or "-" in (parts[0], parts[1]):
            continue
        try:
            adds, dels = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        path, net = parts[2], int(parts[1]) - int(parts[0])
        if net <= 0:
            continue
        if path in append_only:
            refusals.append((path, f"append-only log lost {net} line(s) "
                                   f"(+{adds}/-{dels})"))
        elif is_guarded_area(path):
            before = _head_lines(path)
            if before and net >= CANONICAL_SHRINK_MIN_LINES \
                    and net / before >= CANONICAL_SHRINK_FRACTION:
                refusals.append((path, f"lost {net} of {before} "
                                       f"lines ({net / before:.0%}, +{adds}/-{dels})"))
    return refusals


def _refusal_marker_dir(kind="auto-commit-refusals"):
    """One directory per checkout, so clearing one checkout never touches another."""
    cache = os.environ.get("KIPI_CACHE_HOME") or os.path.join(
        os.path.expanduser("~"), ".cache", "kipi")
    checkout = hashlib.sha256(os.path.abspath(PROJ_DIR).encode()).hexdigest()[:16]
    return os.path.join(cache, kind, checkout)


def clear_refusal_markers():
    """The event is over: the next refusal in this checkout is a NEW event and pages.

    PR #426 review, major: the first version never removed its marker, so "once per
    event" was really "once ever per path set". A second, independent rollback of the
    same files refused correctly and paged nobody, with this checkout's safety net
    halted. Called on every turn end that finds no refusal, which is exactly the
    moment the previous event ended.
    """
    d = _refusal_marker_dir()
    try:
        names = os.listdir(d)
    except OSError:
        return
    for name in names:
        try:
            os.remove(os.path.join(d, name))
        except OSError:
            pass


def page_refusal(refusals):
    """Page Sana's queue ONCE per refusal EVENT. True if a page went out.

    Once, because the condition persists: the shrunk files stay on disk and every
    turn end re-derives the same refusal. The report_skipped scar (51 of 100 #general
    messages) is what a per-turn page becomes.

    An EVENT runs from the first refused turn to the first turn with no refusal
    (clear_refusal_markers), so the marker is keyed by the checkout ALONE. Round 2
    keyed it by the refused path set, and the set shrinks as the operator restores
    files one at a time: every restore produced a new key and a new Linear ticket,
    up to 7 for the 09-10 event (PR #426 review round 2). Linear issues cannot be
    deleted, so over-paging during cleanup is the worse failure.
    """
    key = json.dumps([os.path.abspath(PROJ_DIR), sorted(p for p, _ in refusals)])
    marker = os.path.join(_refusal_marker_dir(), ACTIVE_REFUSAL_MARKER)
    if os.path.exists(marker):
        return False
    notify = os.environ.get("KIPI_AUTOCOMMIT_NOTIFY") or os.path.join(
        PROJ_DIR, "q-system", ".q-system", "scripts", "slack-notify.sh")
    if not os.path.isfile(notify):
        print(f"auto-commit: no pager at {notify}; this refusal reached the "
              "transcript only")
        return False
    first_path, first_reason = refusals[0]
    where = os.path.basename(os.path.abspath(PROJ_DIR))
    if first_path == DIFF_UNREADABLE:
        msg = (f"auto-commit REFUSED in {where}: {first_reason}. It could not "
               "verify that no file loses lines, so it committed nothing.")
    else:
        msg = (f"auto-commit REFUSED in {where}: {len(refusals)} file(s) would lose "
               f"lines, e.g. {first_path}: {first_reason}. Nothing committed; check "
               "for a rollback before committing by hand.")
    r = run_pager(notify, msg)
    if r.returncode != 0:
        print(f"auto-commit: pager failed rc={r.returncode}; will retry next turn")
        return False
    os.makedirs(os.path.dirname(marker), exist_ok=True)
    with open(marker, "w", encoding="utf-8") as fh:
        fh.write(key + "\n")
    return True


def report_refusal(refusals):
    """Stdout (the channel the fleet wiring keeps) AND stderr, then page once."""
    if refusals[0][0] == DIFF_UNREADABLE:
        head = ("auto-commit: REFUSED, committing nothing. It could not read the "
                "diff, so it cannot rule out a loss (ASK-1515):")
    else:
        head = (f"auto-commit: REFUSED, committing nothing. {len(refusals)} file(s) "
                "would lose lines in an unattended commit (ASK-1515):")
    lines = [head]
    lines += [f"  - {p}: {why}" for p, why in refusals]
    if on_skeleton_default_branch():
        # A hand commit here is the drift ASK-5583 removed (PR #879 review round 2, minor).
        lines.append("  The files are untouched on disk and NOT staged. If the loss is "
                     "intended, land it through a worktree branch cut from origin/main "
                     "and a PR; never commit on the skeleton's main.")
    else:
        lines.append("  The files are untouched on disk and NOT staged. If the loss is "
                     "intended, commit it yourself with a real message.")
    text = "\n".join(lines)
    print(text)
    print(text, file=sys.stderr)
    page_refusal(refusals)


# One instance apply runs minutes, never hours; a marker older than this is a
# crashed run whatever its pid says (pids get recycled).
RUN_MARKER_MAX_AGE_S = int(os.environ.get("KIPI_UPDATE_RUN_MARKER_MAX_AGE_S", "7200"))


def fleet_update_in_progress():
    """The fleet updater's run marker, or None when no live run owns this checkout.

    kipi-update.sh writes <git-common-dir>/kipi-update.run ("<pid> <start>") for
    the duration of one instance apply. This hook fires at every turn end of
    every session sitting in the checkout, so on 2026-09-06 it committed the
    updater's half-delivered rules, settings and plugins under its own generic
    messages while the sync was still running, and its pre-commit held
    index.lock for the whole verify (sp-9306036e). A live marker means the
    updater owns the index right now: commit nothing. A marker whose pid is
    dead is a crashed run's leftover: remove it and proceed, so a crash cannot
    silence this safety net forever. The common dir, not the worktree git dir,
    so a linked worktree of the same checkout reads the same marker.
    """
    r = run(["git", "rev-parse", "--git-common-dir"])
    if r.returncode != 0:
        return None
    # `git rev-parse --git-common-dir` answers RELATIVE to the cwd it ran in,
    # and run() executes in PROJ_DIR (CLAUDE_PROJECT_DIR), not in this
    # process's cwd. Resolving against os.getcwd() pointed at the wrong repo
    # whenever the two differed, and a missing marker there reads as "no run
    # in progress": the guard failed open (PR #314 round 2).
    common = r.stdout.strip()
    if not os.path.isabs(common):
        common = os.path.abspath(os.path.join(PROJ_DIR, common))
    marker = os.path.join(common, "kipi-update.run")
    if not os.path.exists(marker):
        return None
    # Two facts have to agree before the marker counts as live: the pid is
    # alive AND the start stamp is younger than RUN_MARKER_MAX_AGE_S. Pid
    # liveness alone is not enough: a marker that survived SIGKILL or a reboot
    # can point at a recycled pid that is some unrelated process, and this
    # hook would then commit nothing on that checkout forever (PR #314
    # review, round 1). A fleet apply of one instance runs minutes, never
    # hours, so an old stamp is a crashed run whatever the pid says.
    try:
        with open(marker, encoding="utf-8") as fh:
            fields = fh.read().split()
        pid = int(fields[0])
        started = time.strptime(fields[1], "%Y-%m-%dT%H:%M:%SZ")
        age_s = time.time() - calendar.timegm(started)
        if age_s > RUN_MARKER_MAX_AGE_S:
            raise ProcessLookupError("marker older than the run bound")
        os.kill(pid, 0)
    except (ValueError, IndexError, ProcessLookupError, FileNotFoundError, OverflowError):
        try:
            os.remove(marker)
        except OSError:
            pass
        return None
    except PermissionError:
        # Alive, owned by another user: still a live writer.
        return f"pid {pid}"
    return f"pid {pid}"


def another_commit_in_flight():
    """A reason string if git's own locks say someone is mid-commit, else None.

    THE THIRD WRITER (sp-4bff1b91, sp-d0ce1966, sp-e06433b8, measured 2026-09-06).
    `fleet_update_in_progress` above coordinates with the ONE writer that agreed to
    leave a marker. This hook is the writer nobody can negotiate with: it fires at
    every turn end in every session on the checkout, and it took no lock at all. Two
    sessions can hold a ref window perfectly and still lose a commit to it.

    Measured that night in one session: three of five git operations died on
    `Unable to create '.git/index.lock'`, and EVERY ONE EXITED 0. A commit that
    reports success while landing nothing is worse than one that refuses.

    WE READ THE LOCKS, WE DO NOT REMOVE THEM. Deleting a lock that a live 8-minute
    pre-commit still owns corrupts that commit's index. kipi-update.sh still sweeps
    HEAD.lock/index.lock/AUTO_MERGE.lock with an unconditional force-delete at the
    top of its instance loop, no pid, mtime or age test at all (~L1915, sp-50119dec;
    an earlier draft of this docstring cited L1714, which is unrelated env-var code).
    Read that citation narrowly: the SAME file is also the one that already solved
    this properly, at ~L1313-1400, where every index write it makes waits for the
    lock to clear, bounded at 600s, with bounded retry and a loud error
    (sp-523c1a25). A Stop hook cannot spend 600s at turn end, so it takes the other
    half of that answer: refuse now, and the next turn end picks the work up.

    NO AGE BOUND ON PURPOSE, unlike the run marker. A commit here holds index.lock
    for the length of its pre-commit, measured at 447-497 seconds here and
    independently at 445s in kipi-update.sh's own note from the same night. Review
    round 2 called that figure false, having measured ~12ms and no lock at all
    during a pre-commit. RE-MEASURED 2026-09-07 over three command shapes against
    a 5s pre-commit hook, and the figure stands: `git commit -m x -- <path>`,
    which is exactly what commit_group runs, holds index.lock (plus a next-index
    lock) for the WHOLE hook; `git commit -a` does too; only `git add` followed by
    a bare `git commit` holds nothing, and that is the one shape this hook never
    uses. Measure the pathspec form, or the number will look invented again. So a
    bound low enough to be useful against a crashed lock would fire constantly
    against healthy ones. A truly orphaned lock is rare, visible, and a human's
    call: "no process holds it AND every live hook's cwd is a worktree" is the test
    that settled it by hand, and it needs `lsof`, which a Stop hook must not spend.

    AND THAT BOUND COSTS LESS THAN THE FIRST DRAFT OF THIS DOCSTRING CHARGED IT.
    Measured 2026-09-07: git itself exits 128 on a held index.lock, and commit_group
    turns ANY non-zero into a `skipped:` line while this hook exits 0. So an orphaned
    lock ALREADY stopped this hook from committing, silently, before this guard
    existed. It replaces a failure found after a 450s pre-commit with a refusal
    that costs nothing. An earlier draft went further and said the guard adds NO
    new silent-outage mode; review round 2 proved that false, and it is true now
    only because of the fix it forced -- the refusal prints on stdout, because the
    fleet wiring discards stderr. See the comment in main(). The genuinely new
    behaviour is the opposite one, and it is frequent rather than rare: a peer
    session's `git status` holds index.lock for a fraction of a second, so some turn
    ends now skip a commit they would have won. Work stays on disk either way.

    --git-dir, NOT --git-common-dir, AND THE TWO GUARDS HERE DISAGREE ON PURPOSE.
    fleet_update_in_progress above reads the COMMON dir because a run marker is a
    claim on the whole checkout. A lock is not: index.lock and HEAD.lock are
    per-worktree. Measured 2026-09-07 -- holding <main>/.git/index.lock does not
    block a `git add` run from a linked worktree, and holding that worktree's own
    lock does (rc=128). So this spelling names exactly the lock that can stop THIS
    checkout. Harmonizing the two would silence the safety net in every linked
    worktree for the eight minutes the main checkout spends inside a pre-commit,
    over a lock none of them would ever contend. Pinned by
    test_a_worktree_does_not_refuse_on_the_main_checkouts_lock, the only test in the
    file that can tell the two spellings apart.
    """
    r = run(["git", "rev-parse", "--git-dir"])
    if r.returncode != 0:
        return None
    git_dir = r.stdout.strip()
    if not os.path.isabs(git_dir):
        git_dir = os.path.abspath(os.path.join(PROJ_DIR, git_dir))
    for name in ("index.lock", "HEAD.lock"):
        path = os.path.join(git_dir, name)
        if os.path.exists(path):
            try:
                age = int(time.time() - os.path.getmtime(path))
                return f"{name} held {age}s"
            except OSError:
                return name
    return None


NOTES_PUBLISH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             os.pardir, ".q-system", "scripts", "notes-publish.py")
NOTES_PUBLISH_TIMEOUT = 60


def publish_notes():
    """Copy session notes onto origin's `kipi/notes` branch (ASK-2190).

    The one step of this hook that talks to a remote, and it does NOT push the
    checked-out branch: notes-publish.py builds a notes-only commit with git
    plumbing and never touches HEAD, the index or the working tree. It exists
    because this hook commits notes on whatever branch is checked out and never
    pushes, so a cloud session (GitHub only) read a months-old handoff.

    Non-fatal and bounded: a missing script, a timeout or any error is one line,
    never an exception, so session exit is never blocked. Its report goes to
    STDOUT, the channel the fleet wiring keeps (see main()).
    """
    script = os.path.normpath(NOTES_PUBLISH)
    if not os.path.isfile(script):
        return
    try:
        r = subprocess.run([sys.executable, script, "--repo", PROJ_DIR],
                           capture_output=True, text=True,
                           timeout=NOTES_PUBLISH_TIMEOUT)
        if r.stdout.strip():
            print(r.stdout.strip())
        if r.returncode != 0:
            print(f"auto-commit: notes-publish exited {r.returncode}: "
                  f"{r.stderr.strip()[-300:]}", file=sys.stderr)
    except subprocess.TimeoutExpired:
        print(f"auto-commit: notes-publish timed out after "
              f"{NOTES_PUBLISH_TIMEOUT}s; notes not published this turn")
    except Exception as e:
        print(f"auto-commit: notes-publish error: {e}", file=sys.stderr)


# A paused merge/rebase/cherry-pick/revert. git reports its conflicted files as
# ordinary changes, so without this guard the autosave staged and committed
# conflict markers (cole-gtm 9e563be, 2026-09-29) and notes-publish would push
# them to kipi/notes. The operation belongs to whoever started it.
GIT_OPERATION_MARKERS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
                         "rebase-merge", "rebase-apply")


def is_remote_session(env=None):
    """True in a Claude Code cloud session, which sets CLAUDE_CODE_REMOTE=true.

    Same reading as notes-publish.py's is_remote_session; kept local because
    this hook must run with nothing importable beside it.
    """
    env = os.environ if env is None else env
    return env.get("CLAUDE_CODE_REMOTE", "").strip().lower() in ("1", "true", "yes")


def git_operation_in_progress():
    """The marker of a paused git operation in this checkout, or None."""
    for marker in GIT_OPERATION_MARKERS:
        r = run(["git", "rev-parse", "--git-path", marker])
        if r.returncode != 0:
            return None
        path = r.stdout.strip()
        if not os.path.isabs(path):
            path = os.path.join(PROJ_DIR, path)
        if os.path.exists(path):
            return marker
    return None


# ASK-4647: .prd-os/ ledgers joined the held set. Measured 2026-11-12: 89e9b619
# ("update prd-os ledgers", judgments-tip.json +4/-4) put local main 2 ahead of
# origin/main, sync_skel_to_main left it alone, and lessons-daily's propagate
# failed 3 nights running. Same drift as the memory case below, other prefix.
SKELETON_MEMORY_PREFIXES = ("q-system/memory/", ".prd-os/")

# The drain lands through a worktree branch cut from origin/<default>, never on the
# shared checkout's default branch. The branch is pushed and a PR is opened; the
# files are then removed from the shared checkout's working tree so the same alert
# does not refire on every turn (ASK-7918).
DRAIN_BRANCH_PREFIX = "sana/auto-commit-drain-"
DRAIN_NAME_ATTEMPTS = 3
DRAIN_ISSUE = "ASK-5583"
HELD_CONTENT_MARKER = "held-content.json"


def skeleton_default_branch():
    """The skeleton's default branch name when it is the checked-out branch.

    None outside the skeleton (instance-registry.json at the root is the same
    self-detection notes-publish uses), or when a non-default branch is checked
    out. The property is the branch, not a path list (ASK-5583).
    """
    if not os.path.isfile(os.path.join(PROJ_DIR, "instance-registry.json")):
        return None
    head = run(["git", "symbolic-ref", "--short", "-q", "HEAD"]).stdout.strip()
    if not head:
        return None
    r = run(["git", "symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD"])
    default = (r.stdout.strip().split("/", 1)[-1]
               if r.returncode == 0 and r.stdout.strip() else "main")
    return default if head == default else None


def on_skeleton_default_branch():
    """True in the skeleton with its default branch checked out."""
    return skeleton_default_branch() is not None


def _unlandable_marker_dir():
    # A different directory from the old held-content marker: a marker written by
    # the old hold-and-alert path must not suppress the new report.
    return _refusal_marker_dir("auto-commit-skeleton-unlandable")


def _marker_matches(marker, key):
    try:
        with open(marker, encoding="utf-8") as fh:
            return fh.read().strip() == key
    except OSError:
        return False


def _write_marker(marker, key):
    os.makedirs(os.path.dirname(marker), exist_ok=True)
    with open(marker, "w", encoding="utf-8") as fh:
        fh.write(key + "\n")


def _keyed_marker(directory, key):
    """One marker per reported set, so two different sets cannot ping-pong."""
    digest = hashlib.sha256(key.encode()).hexdigest()[:16]
    return os.path.join(directory, f"{HELD_CONTENT_MARKER}.{digest}")


def _clear_marker_dir(directory):
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        try:
            os.remove(os.path.join(directory, name))
        except OSError:
            pass


def page_held_content(paths, reason="the PR drain could not take them"):
    """Fallback report for a held set: one alert, never the old hold fingerprint.

    The primary report is a comment on the existing ASK-5583 (report_unlandable).
    This alert exists for the case where that comment cannot be posted. Its text
    deliberately differs from the ASK-7918 alert, whose fingerprint must not fire
    again.
    """
    key = json.dumps([os.path.abspath(PROJ_DIR), sorted(paths)])
    marker = _keyed_marker(_unlandable_marker_dir(), key)
    if _marker_matches(marker, key):
        return False
    notify = os.environ.get("KIPI_AUTOCOMMIT_NOTIFY") or os.path.join(
        PROJ_DIR, "q-system", ".q-system", "scripts", "slack-notify.sh")
    if not os.path.isfile(notify):
        print(f"auto-commit: no pager at {notify}; the unlanded files reached the "
              "transcript only")
        return False
    shown = ", ".join(sorted(paths)[:5]) + (" ..." if len(paths) > 5 else "")
    msg = (f"auto-commit could not drain {len(paths)} file(s) from the skeleton's "
           f"default branch in {os.path.abspath(PROJ_DIR)}: {shown}. {reason}. "
           f"They stay uncommitted in the shared checkout; tracked by {DRAIN_ISSUE}.")
    # The fallback also reaches Linear (slack-notify.sh -> alert-to-linear.py),
    # so it must not carry client names when the primary comment failed.
    msg = _redact_for_linear(msg, shown)
    try:
        r = run_pager(notify, msg)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"auto-commit: unlanded pager failed ({e}); will retry next turn")
        return False
    if r.returncode != 0:
        print(f"auto-commit: unlanded pager failed rc={r.returncode}; will retry "
              "next turn")
        return False
    _write_marker(marker, key)
    return True


def clear_held_content_marker():
    """Clear the legacy hold marker only.

    The fallback pager dedupe markers live in _unlandable_marker_dir. Clearing
    them on a Stop that finds only unclassified files re-sent the same alert on
    every Stop (PR #1660 review, major); they are reconciled against the dirty
    paths instead, and cleared when the tree is clean.
    """
    _clear_marker_dir(_refusal_marker_dir("auto-commit-skeleton-held"))


def clear_unlandable_markers():
    """A clean tree ends the fallback pager event."""
    _clear_marker_dir(_unlandable_marker_dir())


def clear_ask_5583_marker():
    """A clean tree ends the report event; the next one is a new event."""
    _clear_marker_dir(_refusal_marker_dir("auto-commit-skeleton-ask5583"))


def reconcile_ask_5583_markers(current_paths):
    """Forget a report when its paths are no longer all dirty.

    A report is one event for the life of its path set. While any member is
    still dirty the same event persists, even if other files come and go. Once
    a member leaves the tree, the next appearance of that path is a new event,
    even when another held file keeps the tree dirty. Before this, the marker
    survived until the whole tree was clean, so remove/recreate of the same
    path produced one comment forever (PR #1660 review, minor).

    Legacy markers stored only [project, note] and cannot answer whether their
    paths are still dirty. Drop them so they cannot suppress a new report; the
    worst case is one repeated comment after this change ships.
    """
    current = set(current_paths)
    directory = _refusal_marker_dir("auto-commit-skeleton-ask5583")
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        marker = os.path.join(directory, name)
        try:
            with open(marker, encoding="utf-8") as fh:
                key = json.loads(fh.read().strip())
        except (OSError, ValueError):
            continue
        paths = None
        if isinstance(key, list) and len(key) >= 3 and isinstance(key[2], list):
            paths = {str(path) for path in key[2]}
        if paths is not None and paths <= current:
            continue
        try:
            os.remove(marker)
        except OSError:
            pass


def reconcile_unlandable_markers(current_paths):
    """Forget a fallback pager report when its paths are no longer all dirty.

    The primary ASK-5583 marker has the same rule. Clearing fallback markers on
    a Stop with only unclassified work made an unchanged tree page on every
    Stop; leaving them until the tree is wholly clean missed a path removed
    and recreated while another held file kept the tree dirty (PR #1660 review,
    major and minor).
    """
    current = set(current_paths)
    directory = _unlandable_marker_dir()
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        marker = os.path.join(directory, name)
        try:
            with open(marker, encoding="utf-8") as fh:
                key = json.loads(fh.read().strip())
        except (OSError, ValueError):
            continue
        paths = None
        if isinstance(key, list) and len(key) >= 2 and isinstance(key[1], list):
            paths = {str(path) for path in key[1]}
        if paths is not None and paths <= current:
            continue
        try:
            os.remove(marker)
        except OSError:
            pass


def clear_report_markers_for(paths):
    """End the ASK-5583 and fallback report events for paths just landed.

    Reconcile runs at the start of a Stop. A path that drains, then is edited
    and blocked again before the next Stop, is still dirty at that reconcile,
    so the old marker survived a successful drain and suppressed the new report
    (PR #1660 review, minor). Clearing at the moment the path lands closes that
    window. Markers for paths still unlanded are left alone.
    """
    paths = set(paths)
    if not paths:
        return
    stores = ((_refusal_marker_dir("auto-commit-skeleton-ask5583"), 2),
              (_unlandable_marker_dir(), 1))
    for directory, index in stores:
        try:
            names = os.listdir(directory)
        except OSError:
            continue
        for name in names:
            marker = os.path.join(directory, name)
            try:
                with open(marker, encoding="utf-8") as fh:
                    key = json.loads(fh.read().strip())
            except (OSError, ValueError):
                continue
            if not (isinstance(key, list) and len(key) > index
                    and isinstance(key[index], list)):
                continue
            recorded = {str(path) for path in key[index]}
            if not recorded & paths:
                continue
            try:
                os.remove(marker)
            except OSError:
                pass


def _redact_for_linear(text, shown):
    """The report with client/deal terms masked by the repo's own guard.

    A guard that cannot load must not turn the report into a leak: the path
    list is replaced with a count instead of posted verbatim.
    """
    guard = os.environ.get("KIPI_AUTOCOMMIT_CLIENT_GUARD")
    if not guard:
        guard = os.path.normpath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", ".q-system",
            "scripts", "client-name-guard.py"))
        if not os.path.isfile(guard):
            guard = os.path.join(PROJ_DIR, "q-system", ".q-system", "scripts",
                                 "client-name-guard.py")
    if not os.path.isfile(guard):
        return text.replace(shown, "[paths withheld: client-name guard unavailable]")
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("kipi_client_name_guard",
                                                      guard)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.redact(text, module.load_tokens() or [])
    except Exception as e:
        print(f"auto-commit: client-name guard could not redact the report ({e})")
        return text.replace(shown, "[paths withheld: client-name guard unavailable]")


def _post_ask_5583(note, paths):
    """Report unlanded files on the existing ASK-5583, once per note and path set.

    The auto-commit path's consumer is the ticket that already owns landing these
    files. A fresh alert with no consumer is the ASK-7918 defect, so the primary
    route is a comment on ASK-5583, not a new ticket. Best effort: a missing
    linear-sync.py, a missing key or a network failure returns False and the
    caller falls back to the pager.
    """
    script = os.environ.get("KIPI_AUTOCOMMIT_LINEAR_SYNC") or os.path.join(
        PROJ_DIR, "q-system", ".q-system", "scripts", "linear-sync.py")
    if not os.path.isfile(script):
        return False
    key = json.dumps([os.path.abspath(PROJ_DIR), note, sorted(paths)])
    marker = _keyed_marker(_refusal_marker_dir("auto-commit-skeleton-ask5583"), key)
    if _marker_matches(marker, key):
        return True
    evidence = ("auto-commit.py on the skeleton's default branch; the files "
                "remain dirty and uncommitted in the shared checkout")
    try:
        r = subprocess.run(
            [sys.executable, script, "progress", DRAIN_ISSUE, note,
             "--agent", "sana", "--evidence", evidence],
            cwd=PROJ_DIR, capture_output=True, text=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"auto-commit: could not report on {DRAIN_ISSUE} ({e})")
        return False
    if r.returncode != 0:
        print(f"auto-commit: could not report on {DRAIN_ISSUE}: "
              f"{(r.stderr or r.stdout).strip()[-300:]}")
        return False
    _write_marker(marker, key)
    return True


def report_unlandable(paths, reason):
    """Leave `paths` dirty and uncommitted, and report them on ASK-5583."""
    paths = sorted(set(paths))
    if not paths:
        return False
    shown = ", ".join(paths[:5]) + (" ..." if len(paths) > 5 else "")
    note = (f"auto-commit left {len(paths)} file(s) unlanded on the skeleton's "
            f"default branch in {os.path.abspath(PROJ_DIR)}: {shown}. {reason}. "
            f"They stay dirty and uncommitted; tracked by {DRAIN_ISSUE}.")
    print("auto-commit: " + note)
    if _post_ask_5583(_redact_for_linear(note, shown), paths):
        return True
    return page_held_content(paths, reason)


def _git_in(cwd, args, timeout=None, stdin=None):
    return subprocess.run(["git", "-C", cwd] + args, capture_output=True,
                          text=True, timeout=timeout, input=stdin)


def _path_hash(path):
    """The working-tree blob hash of one path, or None when git cannot read it."""
    r = run(["git", "hash-object", "--", path])
    if r.returncode != 0:
        return None
    return r.stdout.strip() or None


def _drain_candidates(paths):
    """(candidates, blocked, tracked). Only auto-commit-owned paths are candidates.

    `paths` already came from group_files, so classify() owns every one of them.
    A path is still not the drain's to take when it is staged (another writer
    claimed it), absent (a deletion), or a .claude loss/new sibling held by
    ASK-4386. Those stay dirty and are reported, never stashed or discarded.
    """
    existing = []
    blocked = []
    for path in sorted(paths):
        full = os.path.join(PROJ_DIR, path)
        if os.path.islink(full) or not os.path.isfile(full):
            blocked.append(path)
        else:
            existing.append(path)
    tracked = set()
    if existing:
        r = run(["git", "ls-files", "-z", "--"] + existing)
        if r.returncode == 0:
            tracked = {p for p in r.stdout.split("\0") if p}
    staged = set()
    r = run(["git", "diff", "--cached", "--name-only", "-z", "HEAD"])
    if r.returncode == 0:
        staged = {p for p in r.stdout.split("\0") if p}
    claude_held = held_claude_paths(existing, PROJ_DIR) if existing else set()
    candidates = []
    for path in existing:
        if path in staged or path in claude_held:
            blocked.append(path)
        else:
            candidates.append(path)
    return sorted(candidates), sorted(set(blocked)), tracked


def _origin_head(default):
    """(local HEAD equals origin/<default>, base sha) for the drain."""
    r = run(["git", "rev-parse", "--verify", "--quiet",
             f"origin/{default}^{{commit}}"])
    if r.returncode != 0 or not r.stdout.strip():
        return False, None
    base = r.stdout.strip()
    head = run(["git", "rev-parse", "HEAD"])
    return head.returncode == 0 and head.stdout.strip() == base, base


def _apply_to_worktree(path, wt, tracked):
    """Copy one path's current content into the drain worktree, race-checked.

    Returns the source's working-tree blob hash on success, else None.
    """
    before = _path_hash(path)
    if before is None:
        return None
    if tracked:
        patch = run(["git", "diff", "--binary", "--no-renames", "HEAD", "--", path])
        if patch.returncode != 0 or not patch.stdout:
            return None
        applied = _git_in(wt, ["apply", "--whitespace=nowarn", "-"],
                          timeout=60, stdin=patch.stdout)
        if applied.returncode != 0:
            return None
    else:
        src = os.path.join(PROJ_DIR, path)
        dst = os.path.join(wt, path)
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(src, "rb") as fh, open(dst, "wb") as out:
                shutil.copyfileobj(fh, out)
            shutil.copymode(src, dst)
        except OSError:
            return None
    # A human writing the file while the drain runs must not have a half-written
    # state committed, and must not have it cleaned away afterwards.
    after = _path_hash(path)
    in_wt = _git_in(wt, ["hash-object", "--", path])
    if after != before or in_wt.returncode != 0 or in_wt.stdout.strip() != before:
        if tracked:
            _git_in(wt, ["restore", "--worktree", "--source=HEAD", "--", path],
                    timeout=60)
        else:
            try:
                os.remove(os.path.join(wt, path))
            except OSError:
                pass
        return None
    return before


def _drop_worktree(root):
    shutil.rmtree(root, ignore_errors=True)
    _git_in(PROJ_DIR, ["worktree", "prune"], timeout=60)


def _drain_branch_name(candidates, attempt=0):
    """The branch name for one drain event. Unique per event, not per second.

    Scar (ASK-7918 cap RCA, 2026-12-24): the name was a one-second-granularity
    UTC stamp plus a digest of the path set, and the name is the drain's ONLY
    de-duplication key. Two Stop hooks draining the same path set inside one
    wall-clock second computed the same name, `git worktree add -b` exited 255
    with "a branch named ... already exists", and a NEW drain event silently
    became a no-op that exited 0. Invisible on a slow box, red on CI, which runs
    the file in 6.6s. Nanoseconds + pid is the convention this module already
    uses for recovery refs (preserve_paused_turn) and temp roots.
    """
    digest = hashlib.sha256("\0".join(candidates).encode()).hexdigest()[:10]
    now_ns = time.time_ns()
    stamp = (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now_ns // 10**9))
             + f"{now_ns % 10**9:09d}")
    tail = f"-{attempt}" if attempt else ""
    return (f"{DRAIN_BRANCH_PREFIX}{DRAIN_ISSUE}-{stamp}-{os.getpid()}-"
            f"{digest}{tail}")


def _open_drain_worktree(candidates, wt, base, attempts=DRAIN_NAME_ATTEMPTS):
    """Open a drain worktree on a fresh branch, retrying a name collision.

    Nanoseconds make a collision vanishingly unlikely; this makes it survivable
    rather than probabilistic, because a collision used to turn a drain event
    into a silent no-op (see _drain_branch_name). Returns (branch, result) with
    the LAST git result, so the caller reports the real git error either way.
    """
    r = None
    for attempt in range(attempts):
        branch = _drain_branch_name(candidates, attempt)
        r = _git_in(PROJ_DIR, ["worktree", "add", "-b", branch, wt, base],
                    timeout=120)
        if r.returncode == 0:
            return branch, r
        if "already exists" not in (r.stderr or "") + (r.stdout or ""):
            return branch, r
        print(f"auto-commit: drain branch {branch} already exists; retrying "
              "with a fresh name")
    return branch, r


def _delete_remote_branch(branch):
    """Best-effort delete of a drain branch whose content moved on."""
    if not branch or not branch.startswith(DRAIN_BRANCH_PREFIX):
        return
    r = _git_in(PROJ_DIR, ["push", "-q", "origin", "--delete", branch],
                timeout=60)
    if r.returncode != 0:
        print(f"auto-commit: could not delete stale drain branch {branch}: "
              f"{(r.stderr or r.stdout).strip()[-200:]}")


def _cleanup_scratch_dir():
    """A same-filesystem scratch dir inside .git, so os.replace is atomic."""
    r = run(["git", "rev-parse", "--absolute-git-dir"])
    base = r.stdout.strip() if r.returncode == 0 else ""
    if not base or not os.path.isdir(base):
        base = os.path.join(PROJ_DIR, ".git")
    try:
        return tempfile.mkdtemp(prefix="kipi-cleanup-", dir=base)
    except OSError:
        return None


def _cleanup_recovery_dir(create=True):
    """Where a landed inode stays linked until the next run proves it quiet."""
    r = run(["git", "rev-parse", "--absolute-git-dir"])
    base = r.stdout.strip() if r.returncode == 0 else ""
    if not base or not os.path.isdir(base):
        base = os.path.join(PROJ_DIR, ".git")
    directory = os.path.join(base, "kipi-cleanup-recovery")
    if not create:
        return directory
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError:
        return None
    return directory


def _discard_cleanup_recovery(blob, meta):
    for path in (blob, meta):
        try:
            os.remove(path)
        except OSError:
            pass


def _restore_cleanup_recovery(record, blob, meta):
    """Put a changed recovery inode back when the working tree is as left."""
    path = record.get("path")
    if not isinstance(path, str):
        return False
    full = os.path.join(PROJ_DIR, path)
    if record.get("left_exists"):
        if not os.path.lexists(full) or _path_hash(full) != record.get("left_hash"):
            return False
    elif os.path.lexists(full):
        return False
    try:
        os.replace(blob, full)
    except OSError:
        return False
    try:
        os.remove(meta)
    except OSError:
        pass
    print(f"auto-commit: a write that landed during cleanup is back at {full}")
    return True


def _reap_cleanup_recoveries():
    """Drop quiet recovery inodes; restore any inode a late writer changed.

    Cleanup unlinks the scratch name but keeps a hard link, so a writer that
    raced the final descriptor census cannot strand its bytes in an unlinked
    inode. On a later run an unchanged inode with no open descriptor can go.
    A changed one goes back to the working tree when that path is still exactly
    as cleanup left it; otherwise it stays linked and is reported.
    """
    directory = _cleanup_recovery_dir(create=False)
    if not os.path.isdir(directory):
        return
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        if not name.endswith(".json"):
            continue
        meta = os.path.join(directory, name)
        blob = meta[:-5] + ".blob"
        try:
            with open(meta, encoding="utf-8") as fh:
                record = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict) or not isinstance(record.get("path"), str):
            continue
        if not os.path.lexists(blob):
            try:
                os.remove(meta)
            except OSError:
                pass
            continue
        if _path_hash(blob) != record.get("hash") or _has_open_descriptor(blob):
            if _restore_cleanup_recovery(record, blob, meta):
                continue
            print(f"auto-commit: a write that raced cleanup is preserved at {blob}")
            continue
        _discard_cleanup_recovery(blob, meta)


def _link_cleanup_recovery(moved, path, tracked, expected, left_exists,
                           left_hash, index):
    directory = _cleanup_recovery_dir()
    if directory is None:
        return None
    ident = f"{time.time_ns()}-{os.getpid()}-{index}"
    blob = os.path.join(directory, ident + ".blob")
    meta = os.path.join(directory, ident + ".json")
    try:
        os.link(moved, blob)
    except OSError:
        return None
    try:
        with open(meta, "w", encoding="utf-8") as fh:
            json.dump({"path": path, "tracked": bool(tracked),
                       "hash": expected, "left_exists": bool(left_exists),
                       "left_hash": left_hash}, fh)
    except OSError:
        _discard_cleanup_recovery(blob, meta)
        return None
    return blob, meta


def _index_mode(path):
    r = run(["git", "ls-files", "-s", "-z", "--", path])
    if r.returncode == 0 and r.stdout:
        first = r.stdout.split("\0", 1)[0]
        if first.split(" ", 1)[0] == "100755":
            return 0o755
    return 0o644


def _head_file(path, scratch, name):
    """The HEAD blob of a tracked path, as a real file in scratch."""
    r = subprocess.run(["git", "-C", PROJ_DIR, "show", f"HEAD:{path}"],
                       capture_output=True)
    if r.returncode != 0:
        return None
    out = os.path.join(scratch, name)
    try:
        with open(out, "wb") as fh:
            fh.write(r.stdout)
        os.chmod(out, _index_mode(path))
    except OSError:
        return None
    return out


def _put_back(moved, full, scratch, tag):
    """Restore a moved file, never overwriting a path that appeared meanwhile."""
    if not os.path.lexists(full):
        try:
            os.replace(moved, full)
            return True
        except OSError:
            return False
    recovery = os.path.join(
        os.path.dirname(full),
        f".{os.path.basename(full)}.kipi-recovered-{os.getpid()}-{tag}")
    try:
        os.replace(moved, recovery)
        print(f"auto-commit: a concurrent write at {full} was kept; the drained "
              f"copy is at {recovery}")
    except OSError:
        pass
    return False


def _has_open_descriptor(path):
    """True when a process holds `path` open, or when that cannot be known.

    Cleanup calls this after moving the path out of the shared checkout. A
    writer that opened it before the move still owns the inode, so unlinking
    would strand that writer's next write. Linux is read through /proc; macOS
    through lsof. A missing or failed census fails closed, leaving the file
    dirty rather than risking the write (PR #1660 review, major).
    """
    try:
        st = os.stat(path)
    except OSError:
        return True
    if os.path.isdir("/proc/self/fd"):
        wanted = (st.st_dev, st.st_ino)
        try:
            names = os.listdir("/proc")
        except OSError:
            names = []
        checked = False
        for name in names:
            if not name.isdigit():
                continue
            fd_dir = os.path.join("/proc", name, "fd")
            try:
                fds = os.listdir(fd_dir)
            except OSError:
                continue
            checked = True
            for fd in fds:
                try:
                    other = os.stat(os.path.join(fd_dir, fd))
                except OSError:
                    continue
                if (other.st_dev, other.st_ino) == wanted:
                    return True
        if checked:
            return False
    lsof = shutil.which("lsof")
    if lsof is None:
        for candidate in ("/usr/sbin/lsof", "/usr/bin/lsof"):
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                lsof = candidate
                break
    if lsof is None:
        return True
    try:
        r = subprocess.run([lsof, "-n", "-P", "-F", "p", "--", path],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return True
    if r.returncode == 1:
        return False
    if r.returncode != 0:
        return True
    return bool(r.stdout.strip())


def _cleanup_landed(entries):
    """Remove the landed copies from the shared checkout, only if unchanged.

    entries are (path, tracked, expected working-tree blob hash). The path is
    moved aside first and the moved inode is re-hashed, so a write that lands
    after the first check is carried by the rename and restored. A writer that
    still holds the moved inode open makes the cleanup unsafe: the write may
    land after the re-hash, and unlinking would strand it. That case is restored
    too, not reported landed (PR #1660 review, major).

    The last descriptor census cannot be atomic with the unlink. A hard link to
    the moved inode therefore stays in the git dir: a write that lands before,
    during, or after the unlink remains reachable, and a later run either drops
    the quiet link or puts the changed inode back. Nothing is reported landed
    until the post-unlink inode is known unchanged with no writer.
    """
    _reap_cleanup_recoveries()
    landed = []
    left = []
    scratch = None
    keep_scratch = False
    for index, (path, tracked, expected) in enumerate(entries):
        if _path_hash(path) != expected:
            left.append(path)
            continue
        if tracked:
            staged = run(["git", "diff", "--cached", "--name-only", "-z",
                          "HEAD", "--", path])
            if staged.returncode != 0 or staged.stdout.strip("\0"):
                left.append(path)
                continue
        else:
            in_index = run(["git", "ls-files", "-z", "--", path])
            if in_index.returncode != 0 or in_index.stdout.strip("\0"):
                left.append(path)
                continue
        if scratch is None:
            scratch = _cleanup_scratch_dir()
            if scratch is None:
                left.append(path)
                continue
        full = os.path.join(PROJ_DIR, path)
        moved = os.path.join(scratch, f"{index}.src")
        try:
            os.replace(full, moved)
        except OSError:
            left.append(path)
            continue
        open_before = _has_open_descriptor(moved)
        moved_hash = _path_hash(moved)
        if open_before or moved_hash != expected or _has_open_descriptor(moved):
            if not _put_back(moved, full, scratch, index):
                keep_scratch = True
            left.append(path)
            continue
        recovery = _link_cleanup_recovery(moved, path, tracked, expected,
                                          False, None, index)
        if recovery is None:
            if not _put_back(moved, full, scratch, index):
                keep_scratch = True
            left.append(path)
            continue
        blob, meta = recovery
        left_exists = False
        left_hash = None
        if tracked:
            head_file = _head_file(path, scratch, f"{index}.head")
            if head_file is None:
                _discard_cleanup_recovery(blob, meta)
                if not _put_back(moved, full, scratch, index):
                    keep_scratch = True
                left.append(path)
                continue
            left_hash = _path_hash(head_file)
            linked = False
            try:
                os.link(head_file, full)
                linked = True
            except FileExistsError:
                pass
            except OSError:
                _discard_cleanup_recovery(blob, meta)
                if not _put_back(moved, full, scratch, index):
                    keep_scratch = True
                left.append(path)
                continue
            finally:
                try:
                    os.remove(head_file)
                except OSError:
                    pass
            if not linked:
                _discard_cleanup_recovery(blob, meta)
                if os.path.lexists(full):
                    try:
                        os.remove(moved)
                    except OSError:
                        keep_scratch = True
                elif not _put_back(moved, full, scratch, index):
                    keep_scratch = True
                left.append(path)
                continue
            left_exists = True
        try:
            with open(meta, "w", encoding="utf-8") as fh:
                json.dump({"path": path, "tracked": bool(tracked),
                           "hash": expected, "left_exists": left_exists,
                           "left_hash": left_hash}, fh)
        except OSError:
            pass
        try:
            os.remove(moved)
        except OSError:
            _discard_cleanup_recovery(blob, meta)
            keep_scratch = True
            left.append(path)
            continue
        open_after = _has_open_descriptor(blob)
        if open_after or _path_hash(blob) != expected:
            record = {"path": path, "tracked": bool(tracked),
                      "hash": expected, "left_exists": left_exists,
                      "left_hash": left_hash}
            if not _restore_cleanup_recovery(record, blob, meta):
                print(f"auto-commit: a write that raced cleanup is preserved "
                      f"at {blob}")
            left.append(path)
            continue
        landed.append(path)
    if scratch is not None:
        if keep_scratch:
            print(f"auto-commit: cleanup scratch kept at {scratch}")
        else:
            shutil.rmtree(scratch, ignore_errors=True)
    return landed, left


def _acquire_drain_lock():
    """Non-blocking single-flight for the whole drain. False = another run owns it."""
    try:
        import fcntl
    except ImportError:
        return None
    directory = _refusal_marker_dir("auto-commit-drain-lock")
    try:
        os.makedirs(directory, exist_ok=True)
        fh = open(os.path.join(directory, "lock"), "a+")
    except OSError:
        return None
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return False
    return fh


def _release_drain_lock(fh):
    if fh is None:
        return
    try:
        import fcntl
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except (ImportError, OSError):
        pass
    try:
        fh.close()
    except OSError:
        pass


def _reap_cleanup_recoveries_single_flight():
    """Reap recovery inodes on a clean Stop, never during another drain."""
    lock = _acquire_drain_lock()
    if lock is False:
        return
    try:
        _reap_cleanup_recoveries()
    finally:
        _release_drain_lock(lock)


def _drain_publication_file():
    """Where a successful drain records its PR for cleanup-only retries."""
    return os.path.join(
        _refusal_marker_dir("auto-commit-drain-publications"),
        "publications.json")


def _read_drain_publications():
    """Valid publication records; a corrupt file is treated as none."""
    try:
        with open(_drain_publication_file(), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    publications = data.get("publications") if isinstance(data, dict) else None
    if not isinstance(publications, list):
        return []
    valid = []
    for pub in publications:
        if not isinstance(pub, dict) or not isinstance(pub.get("entries"), list):
            continue
        entries = []
        for entry in pub["entries"]:
            if (isinstance(entry, dict)
                    and isinstance(entry.get("path"), str)
                    and isinstance(entry.get("tracked"), bool)
                    and isinstance(entry.get("hash"), str)):
                entries.append({"path": entry["path"],
                                "tracked": entry["tracked"],
                                "hash": entry["hash"]})
        if entries:
            valid.append({"branch": str(pub.get("branch") or ""),
                          "url": str(pub.get("url") or ""),
                          "entries": entries})
    return valid


def _write_drain_publications(publications):
    path = _drain_publication_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"publications": publications}, fh)
        os.replace(tmp, path)
        return True
    except OSError as e:
        print(f"auto-commit: could not record the drain publication ({e})")
        return False


def _record_drain_publication(branch, url, entries):
    """Record a pushed PR before cleanup, so a later Stop retries cleanup only."""
    publications = _read_drain_publications()
    publications.append({
        "branch": branch,
        "url": url,
        "entries": [{"path": path, "tracked": tracked, "hash": expected}
                    for path, tracked, expected in entries],
    })
    return _write_drain_publications(publications)


def _set_drain_publication_entries(branch, entries):
    """Keep only the still-unlanded entries of a publication, or remove it."""
    publications = _read_drain_publications()
    kept = []
    for pub in publications:
        if pub["branch"] != branch:
            kept.append(pub)
            continue
        remaining = [{"path": path, "tracked": tracked, "hash": expected}
                     for path, tracked, expected in entries]
        if remaining:
            pub["entries"] = remaining
            kept.append(pub)
    _write_drain_publications(kept)


def _create_drain_pr(branch, default, count):
    """Open the drain PR. Returns its URL, or None on any gh failure."""
    title = f"chore({DRAIN_ISSUE}): land auto-commit content held on skeleton {default}"
    body = (f"Automated drain of {count} file(s) the auto-commit path "
            f"owns on the skeleton's {default}. Local {default} takes no "
            f"unattended commit.\n\nRefs: {DRAIN_ISSUE}")
    try:
        pr = subprocess.run(
            ["gh", "pr", "create", "--base", default, "--head", branch,
             "--title", title, "--body", body],
            cwd=PROJ_DIR, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"auto-commit: gh pr create failed ({e}); branch {branch} is pushed")
        return None
    if pr.returncode != 0:
        print(f"auto-commit: gh pr create failed rc={pr.returncode}: "
              f"{(pr.stderr or pr.stdout).strip()[-300:]}; branch {branch} "
              "is pushed")
        return None
    return pr.stdout.strip().splitlines()[-1] if pr.stdout.strip() else branch


def _retry_published_cleanups(paths):
    """Retry the cleanup half of PRs this checkout already published.

    Returns (landed, left, covered). `covered` paths must not be published
    again while their PR exists. Publication and cleanup used to be one
    transaction: a transient open descriptor left the file dirty after the PR
    was created, and the next Stop opened a second PR for identical content
    (PR #1660 review, major).
    """
    dirty = set(paths)
    landed = []
    left = []
    covered = set()
    remaining = []
    changed = False
    for pub in _read_drain_publications():
        entries = [(entry["path"], entry["tracked"], entry["hash"])
                   for entry in pub["entries"]]
        if not pub["url"]:
            # The branch is pushed but its PR was never created. Retry that one
            # branch instead of pushing an identical new branch on every Stop
            # (PR #1660 review, major). A changed path or hash means the branch
            # no longer matches the tree: delete it and drain the new bytes.
            current = []
            stale = False
            for entry in entries:
                path, _tracked, expected = entry
                if path not in dirty or _path_hash(path) != expected:
                    stale = True
                    break
                current.append(entry)
            if stale:
                _delete_remote_branch(pub["branch"])
                changed = True
                continue
            url = _create_drain_pr(
                pub["branch"], skeleton_default_branch() or "main", len(current))
            if url is None:
                covered.update(entry[0] for entry in current)
                left.extend(entry[0] for entry in current)
                remaining.append(pub)
                continue
            pub["url"] = url
            changed = True
            entries = current
            print(f"auto-commit: opened {url} for {len(entries)} file(s) "
                  f"({pub['branch']})")
        current = []
        for entry in entries:
            path, _tracked, expected = entry
            if path not in dirty:
                changed = True
                continue
            if _path_hash(path) != expected:
                # The path was edited after its PR was published, so that PR
                # no longer covers the working-tree bytes. Drop the stale
                # record and let the new content drain instead of keeping it
                # covered forever (PR #1660 review, major).
                changed = True
                continue
            current.append(entry)
        covered.update(entry[0] for entry in current)
        done, still = _cleanup_landed(current)
        landed.extend(done)
        left.extend(still)
        still_set = set(still)
        keep = [entry for entry in current if entry[0] in still_set]
        if keep:
            pub["entries"] = [{"path": path, "tracked": tracked, "hash": expected}
                              for path, tracked, expected in keep]
            remaining.append(pub)
        if len(keep) != len(entries):
            changed = True
    if changed:
        _write_drain_publications(remaining)
    return sorted(set(landed)), sorted(set(left)), covered


def _drain_skeleton_content_locked(paths):
    """Land auto-commit-owned content through a worktree branch and a PR.

    Returns (landed, unlanded) path lists. The shared checkout's default branch
    is never committed to, reset, stashed or checked out. Unlanded paths are left
    exactly as they were found.
    """
    paths = sorted(set(paths))
    if not paths:
        return [], []
    default = skeleton_default_branch()
    if default is None:
        return [], paths

    retry_landed, retry_left, covered = _retry_published_cleanups(paths)
    landed = list(retry_landed)
    unlanded = list(retry_left)

    def result(extra_landed=(), extra_unlanded=()):
        all_landed = set(landed) | set(extra_landed)
        all_unlanded = (set(unlanded) | set(extra_unlanded)) - all_landed
        return sorted(all_landed), sorted(all_unlanded)

    if any(not pub["url"] for pub in _read_drain_publications()):
        # A pushed branch still has no PR, so gh is failing. Do not push another
        # branch for any content until that PR exists (PR #1660 review, major).
        return result(extra_unlanded=paths)

    candidates, blocked, tracked = _drain_candidates(paths)
    candidates = [p for p in candidates if p not in covered]
    for path in blocked:
        print(f"auto-commit: not drained {path} (staged, absent, or a held "
              ".claude loss); it stays uncommitted")
    unlanded.extend(p for p in blocked if p not in unlanded)
    at_origin, base = _origin_head(default)
    if not at_origin:
        print(f"auto-commit: the skeleton's {default} is not at origin/{default}; "
              "nothing drained")
        return result(extra_unlanded=paths)
    if not candidates:
        return result()
    root = tempfile.mkdtemp(prefix="kipi-auto-commit-drain-")
    wt = os.path.join(root, "wt")
    branch, r = _open_drain_worktree(candidates, wt, base)
    if r.returncode != 0:
        print(f"auto-commit: could not open a drain worktree at origin/{default}: "
              f"{(r.stderr or r.stdout).strip()[-300:]}")
        _drop_worktree(root)
        return result(extra_unlanded=paths)
    applied = []
    entries = []
    for path in candidates:
        expected = _apply_to_worktree(path, wt, path in tracked)
        if expected is not None:
            applied.append(path)
            entries.append((path, path in tracked, expected))
        else:
            unlanded.append(path)
    if not applied:
        print("auto-commit: no held file could be applied to the drain worktree")
        _drop_worktree(root)
        return result()
    header = (f"chore: land {len(applied)} auto-commit content file(s) from "
              "skeleton main")
    body = [f"- {p}" for p in applied[:20]]
    if len(applied) > 20:
        body.append(f"- ... and {len(applied) - 20} more files")
    body += ["", f"Refs: {DRAIN_ISSUE} (auto-commit skeleton drain; local main "
                 "takes no unattended commit)"]
    msg = header + "\n\n" + "\n".join(body)
    staged = _git_in(wt, ["add", "--sparse", "--"] + applied, timeout=60)
    committed = (staged.returncode == 0 and
                 _git_in(wt, ["commit", "-m", msg, "--"] + applied,
                         timeout=1800).returncode == 0)
    if not committed:
        print("auto-commit: the drain worktree commit failed; the held files stay "
              "uncommitted")
        _drop_worktree(root)
        return result(extra_unlanded=applied)
    pushed = _git_in(wt, ["push", "-q", "origin",
                          f"HEAD:refs/heads/{branch}"], timeout=180)
    if pushed.returncode != 0:
        print(f"auto-commit: pushing {branch} failed; the held files stay "
              "uncommitted")
        _drop_worktree(root)
        return result(extra_unlanded=applied)
    url = _create_drain_pr(branch, default, len(applied))
    if url is None:
        # The branch is already pushed. Keep it as a pending publication so the
        # next Stop retries this same PR instead of pushing another identical
        # branch (PR #1660 review, major).
        _record_drain_publication(branch, "", entries)
        _drop_worktree(root)
        return result(extra_unlanded=applied)
    print(f"auto-commit: opened {url} for {len(applied)} file(s) from the "
          f"skeleton's {default} ({branch})")
    _record_drain_publication(branch, url, entries)
    _drop_worktree(root)
    new_landed, left = _cleanup_landed(entries)
    _set_drain_publication_entries(
        branch, [entry for entry in entries if entry[0] in set(left)])
    return result(extra_landed=new_landed, extra_unlanded=left)


def drain_skeleton_content(paths):
    """Single-flight the drain, then re-read the tree before copying anything.

    A second Stop while the first is still draining must not open a duplicate
    PR. Once it gets the lock it re-reads the changed paths, because the first
    run may already have cleaned them.
    """
    lock = _acquire_drain_lock()
    if lock is False:
        print("auto-commit: another drain is already running; leaving these "
              "files for that run")
        return [], []
    try:
        current = get_changed_files()
        fresh = [p for p in sorted(set(paths)) if p in current]
        if not fresh:
            return [], []
        return _drain_skeleton_content_locked(fresh)
    finally:
        _release_drain_lock(lock)


def hold_skeleton_default_branch(groups):
    """Commit NOTHING on the skeleton's default branch (ASK-3525..ASK-7918).

    Memory/ledgers stay held: they are machine state, not work to land. Content
    the auto-commit path owns is drained through a worktree branch and a PR, so
    local main stays at origin/main AND the files reach origin. Anything the
    drain cannot take stays dirty and is reported on the existing ASK-5583 rather
    than re-alerting the hold with no consumer.
    """
    if not on_skeleton_default_branch():
        return groups
    held = [p for paths in groups.values() for p in paths]
    content = sorted(p for p in held if not p.startswith(SKELETON_MEMORY_PREFIXES))
    for p in sorted(held):
        kind = "memory/ledger" if p.startswith(SKELETON_MEMORY_PREFIXES) else "content"
        if p in content:
            print(f"auto-commit: skeleton default branch: held {kind} {p} "
                  "(uncommitted, so local main stays at origin/main); draining "
                  "it through a worktree branch and PR")
        else:
            print(f"auto-commit: skeleton default branch: held {kind} {p} "
                  "(uncommitted, so local main stays at origin/main)")
    if content:
        landed, unlanded = drain_skeleton_content(content)
        if landed:
            # A landed path's earlier report is over. Do not let its marker
            # dedupe a distinct blocked edit before the next clean Stop.
            clear_report_markers_for(landed)
        for path in landed:
            print(f"auto-commit: landed {path} from the shared checkout; its "
                  "working-tree copy is clean")
        if unlanded:
            report_unlandable(unlanded, "the PR drain could not take them")
        else:
            clear_held_content_marker()
    return {}

# Every fleet issue branch is "sana/<issue>" (linear-worker.sh, converge.sh, pr-owner.py
# OWN_PREFIX). Kept for a main checkout that has an agent branch checked out.
AGENT_BRANCH_PREFIX = "sana/"


def agent_tree():
    """Why this checkout is an agent's tree, or None.

    why (ASK-6026): this hook commits on whatever branch is checked out. In an agent's
    tree that is the agent's PR branch, so a turn end swept its half-done work into a
    generic commit: 3da0d9f6 "chore: update system infrastructure" on sana/ask-6019,
    2026-11-30, no ASK id, ahead of the agent's own commit, and its diff --stat then
    missed the file. The agent commits its own work with a real message; this net is
    not needed there. worktree-reaper.py removes a dirty tree only after its salvage arm
    (ASK-6174) saved every modified and untracked file to refs/kipi-salvage/* and, for
    commits not on a remote, a verified bundle on a second volume. Ignored files are
    not saved, the same as when the reaper removes a clean tree, so work kept only in
    a gitignored path does not survive removal.

    THE PROPERTY IS "LINKED", NOT A PATH LIST (PR #957 review, sp-53a960ed). Round 1
    listed .wt/, round 2 added .claude/worktrees/, and the review then found live trees
    under ~/.local/state/kipi/wt/, ~/projects/kipi-wt-* and session scratchpads. Every
    one is a `git worktree add` tree, and so is every launchd job checkout (detached,
    pinned to origin/main, where a commit is drift). Measured 2026-11-30: no caller of
    this hook wants a commit in a linked tree; the only callers are the Stop hook in
    settings.json / settings-template.json, and humans work in the main checkout.
    """
    head = run(["git", "symbolic-ref", "--short", "-q", "HEAD"]).stdout.strip()
    if head.startswith(AGENT_BRANCH_PREFIX):
        return f"branch {head}"
    gd = run(["git", "rev-parse", "--absolute-git-dir"]).stdout.strip()
    cd = run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"]).stdout.strip()
    if gd and cd and os.path.realpath(gd) != os.path.realpath(cd):
        top = run(["git", "rev-parse", "--show-toplevel"]).stdout.strip()
        return f"linked worktree {top}"
    return None


def hold_agent_tree(groups):
    """Commit NOTHING in an agent's issue tree (ASK-6026). Files stay on disk."""
    why = agent_tree()
    if why is None:
        return groups
    for p in sorted(p for paths in groups.values() for p in paths):
        print(f"auto-commit: agent tree ({why}): held {p} (uncommitted; the agent "
              "commits its own work with its issue id)")
    return {}


RECOVERY_REF_BASE = "refs/kipi/recovery/paused-merge"
RECOVERY_KEEP = 20
RECOVERY_MAX_AGE_DAYS = 30


def preserve_paused_turn():
    """Snapshot the working tree onto a per-worktree recovery ref without touching the merge.

    SCAR (ASK-4361): a paused merge made main() return before anything ran, so a
    session that died mid-merge lost the whole turn with nothing to recover from.
    Committing is not an option (cole-gtm 9e563be swept conflict markers into a
    commit), and `git stash` rewrites the working tree. This uses plumbing on a
    THROWAWAY index: a copy of the tree's own index (or read-tree HEAD when there is
    none), add -A --sparse, write-tree, commit-tree with NO parent, update-ref.
    HEAD, the real index, MERGE_HEAD and the working tree are never written.
    Non-fatal and bounded. Returns (ref, sha), or (None, reason).

    REVIEW round 2 (PR #1069): the snapshot has NO parent. With HEAD as parent,
    `for-each-ref --contains HEAD` named this ref for the worktree after the merge
    was aborted, which flipped disk_janitor's "detached HEAD on no ref, may be the
    only copy of a commit" keep-gate to delete. The snapshot needs the tree, not the
    ancestry; restore and `diff HEAD` both work on a parentless commit. The ring is
    also keyed to content: a turn whose tree equals the newest snapshot's reuses
    that ref, so no-op turns cannot evict the snapshot that held the work.

    REVIEW round 1 (PR #1066): the first cut wrote ONE global ref, but refs/kipi/
    is shared by every linked worktree and a later turn replaced an earlier
    snapshot with no reflog, so gc pruned it after the session was told the turn
    was saved. Each snapshot now gets its own ref, keyed by this worktree's git
    dir and stamped with the UTC time, and only the newest RECOVERY_KEEP of this
    worktree's are kept. The stamp is the time the snapshot was FIRST
    written (a reused same-tree snapshot keeps its original stamp), and it is what
    the 30-day prune reads. Gitignored files are NOT in it (add -A honours .gitignore).
    """
    import tempfile
    try:
        head = run(["git", "rev-parse", "--verify", "HEAD"])
        if head.returncode != 0:
            return None, "no HEAD"
        gd = run(["git", "rev-parse", "--absolute-git-dir"])
        git_dir = gd.stdout.strip()
        with tempfile.TemporaryDirectory() as tmp:
            # The throwaway index is scoped to these child processes through env=,
            # not by mutating this process's environment. (PR #1066: CI failed on the
            # literal "-p" in the commit-tree argv, which test-subscription-only.sh
            # reads as `claude -p`. The argv now has no parent flag at all, so the
            # literal is gone; a test pins that.)
            idx = os.path.join(tmp, "index")
            env = dict(os.environ, GIT_INDEX_FILE=idx)
            # A copy of the tree's own index keeps the skip-worktree bits, so a hidden
            # file that is not on disk stays as it is in HEAD and is not recorded as
            # deleted; --sparse takes edits and new files on hidden paths. Same as
            # worktree-reaper.py _snapshot_attempt (ASK-7790, rca-snapshot-assumes-full-tree-2026-12-23).
            real_index = os.path.join(git_dir, "index") if gd.returncode == 0 and git_dir else ""
            if real_index and os.path.exists(real_index):
                shutil.copyfile(real_index, idx)
                cmds = (["git", "add", "-A", "--sparse"],)
            else:
                cmds = (["git", "read-tree", "HEAD"], ["git", "add", "-A", "--sparse"])
            for cmd in cmds:
                step = run(cmd, env=env, timeout=60)
                if step.returncode != 0:
                    return None, f"git {cmd[1]} failed: {(step.stderr or '').strip()[:200]}"
            tree = run(["git", "write-tree"], env=env, timeout=60)
            if tree.returncode != 0:
                return None, f"git write-tree failed: {(tree.stderr or '').strip()[:200]}"
            wt = hashlib.sha1((git_dir or PROJ_DIR).encode()).hexdigest()[:10]
            # Same tree as this worktree's newest snapshot: reuse it, write nothing.
            newest = run(["git", "for-each-ref", "--sort=-refname", "--count=1",
                          "--format=%(refname) %(objectname) %(tree)", f"{RECOVERY_REF_BASE}/{wt}/"])
            parts = newest.stdout.split()
            if len(parts) == 3 and parts[2] == tree.stdout.strip():
                return parts[0], parts[1]
            commit = run(["git", "-c", "user.name=auto-commit", "-c", "user.email=auto-commit@localhost",
                          "commit-tree", tree.stdout.strip(),
                          "-m", "auto-commit recovery snapshot taken during a paused git operation"],
                         env=env, timeout=60)
            if commit.returncode != 0:
                return None, f"git commit-tree failed: {(commit.stderr or '').strip()[:200]}"
            sha = commit.stdout.strip()
            # Nanosecond tail (review round 2): two turns inside one second must not
            # share a name, and the all-zero old value makes update-ref CREATE-ONLY,
            # so a collision fails loudly instead of replacing the earlier snapshot.
            now_ns = time.time_ns()
            ref = (f"{RECOVERY_REF_BASE}/{wt}/"
                   f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now_ns // 10**9))}{now_ns % 10**9:09d}")
            upd = run(["git", "update-ref", ref, sha, "0" * 40])
            if upd.returncode != 0:
                return None, f"git update-ref failed: {(upd.stderr or '').strip()[:200]}"
            mine = run(["git", "for-each-ref", "--sort=-refname", "--format=%(refname)",
                        f"{RECOVERY_REF_BASE}/{wt}/"])
            for old in mine.stdout.split()[RECOVERY_KEEP:]:
                run(["git", "update-ref", "-d", old])
            # Refs of a deleted worktree have no "mine" to prune them, so anything in
            # the shared store older than RECOVERY_MAX_AGE_DAYS goes too (review round 2).
            cutoff = time.strftime("%Y%m%dT%H%M%SZ",
                                   time.gmtime(time.time() - RECOVERY_MAX_AGE_DAYS * 86400))
            allr = run(["git", "for-each-ref", "--format=%(refname)", f"{RECOVERY_REF_BASE}/"])
            for old in allr.stdout.split():
                if old.rsplit("/", 1)[-1][:16] < cutoff:
                    run(["git", "update-ref", "-d", old])
            return ref, sha
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def main():
    paused =git_operation_in_progress()
    if paused is not None:
        # A cloud session commits nothing (is_remote_session scar), so it gets no
        # snapshot object or ref either.
        snap = None if is_remote_session() else preserve_paused_turn()
        if snap and snap[0]:
            saved = (f"this turn's tracked and untracked files (not gitignored ones) are "
                     f"saved on {snap[0]} ({snap[1][:8]}) without touching the merge (kept: the "
                     f"newest {RECOVERY_KEEP} per worktree, none older than {RECOVERY_MAX_AGE_DAYS} days); "
                     f"recover a file with `git restore --source={snap[0]} --worktree -- <path>` "
                     "(--worktree leaves the merge's index alone)")
        elif is_remote_session():
            saved = "cloud session: no recovery snapshot"
        else:
            saved = f"the recovery snapshot could not be written ({snap[1]})"
        print(f"auto-commit: git merge in progress ({paused}); committing nothing, "
              f"notes not published; {saved}. Finish or abort it first.")
        return
    try:
        _commit_main()
    finally:
        publish_notes()


def _commit_main():
    # Check we're in a git repo
    r = run(["git", "rev-parse", "--is-inside-work-tree"])
    if r.returncode != 0:
        return

    # STDOUT, NOT STDERR, AND THAT IS THE WHOLE POINT (review round 2, major).
    # settings-template.json wires this hook as `... auto-commit.py 2>/dev/null
    # || true` at line 395, the single wiring of it, and that is the copy the fleet
    # updater installs on every instance. So stderr is DISCARDED on 22+ checkouts.
    # (An earlier draft of this comment said "lines 380 and 406". Those came from
    # a checkout with local edits to that file and point at unrelated hooks. A
    # scar comment with a wrong pointer reads as coverage, which is the exact
    # defect this PR was reviewed for; re-derive line numbers from the tree you
    # are actually shipping.)
    # The behaviour these guards replaced reported a lock collision on STDOUT,
    # as commit_group's `skipped:` line naming the file and git's own error, and
    # that line survived the redirect. Returning early with a stderr-only
    # message made the safety net go quiet with literally zero output: an
    # orphaned index.lock (no age bound, by design) would switch this hook off
    # on that checkout forever and print nothing anywhere. The message is the
    # only thing that tells a human to go look, so it has to reach the channel
    # that survives. Pinned by
    # test_a_refusal_reaches_the_channel_the_fleet_wiring_keeps.
    # UNDER --detach THAT CHANNEL IS THE LOG (ASK-2824). The wiring is async, and an
    # async hook's stdout is shown nowhere either: 0 lines of this hook's output in
    # the 40 newest consulting transcripts, measured 2026-10-22. The worker's stdout
    # is <git-dir>/kipi-auto-commit.log, and the parent prints that path. Pinned by
    # test_the_shipped_invocation_writes_its_refusals_to_the_log.
    # A CLOUD SESSION COMMITS NOTHING (sp-8680be69). A cloud routine works in a
    # fresh clone and commits exactly the paths its prompt allowlists. This hook
    # fired at a turn end of the weekly lessons routine, committed
    # q-system/memory/.sycophancy-monthly-stamp onto local main before the routine
    # cut its branch, and the branch carried it to PR #515 on the PUBLIC repo. The
    # routine's allowlist checked the index, not the branch, so it never saw it.
    # A cloud clone is thrown away at session end: there is no work to save here,
    # only stray writes to ship. publish_notes still runs; it has its own
    # remote-session handling.
    if is_remote_session():
        print("auto-commit: cloud session (CLAUDE_CODE_REMOTE); committing "
              "nothing. A routine commits its own allowlisted paths.")
        return

    live_run = fleet_update_in_progress()
    if live_run is not None:
        print(f"auto-commit: fleet updater run in progress ({live_run}); "
              "committing nothing")
        return

    held = another_commit_in_flight()
    if held is not None:
        print(f"auto-commit: another commit is in flight ({held}); "
              "committing nothing. The next turn end picks this work up.")
        return

    files = get_changed_files()
    if not files:
        # A drain can leave a late descriptor write in a recovery inode while
        # the shared tree is clean at HEAD. Reap before declaring "no changes"
        # so the bytes come back, then read the tree again (PR #1660 review,
        # major). Single-flight: a concurrent drain owns its own recoveries.
        _reap_cleanup_recoveries_single_flight()
        files = get_changed_files()
    if not files:
        clear_refusal_markers()
        clear_commit_refusal_marker()
        # The held set is gone (landed and held aside, or cleaned): the next hold of
        # the same paths is a new event and pages again (PR #879 review round 2, major).
        clear_held_content_marker()
        clear_unlandable_markers()
        # The tree is clean, so the ASK-5583 report event has ended too. A tree
        # that stays dirty with unclassified files never reaches this path, which
        # is what keeps its comment from repeating on every Stop.
        clear_ask_5583_marker()
        print("auto-commit: no changes")
        return

    if on_skeleton_default_branch():
        # A report ends when any of its paths leaves the tree, not only when
        # the whole tree is clean (PR #1660 review, minor).
        reconcile_ask_5583_markers(files)
        reconcile_unlandable_markers(files)

    groups, unclassified = group_files(files)
    groups, sparse_held = hold_sparse_deletions(groups)
    report_sparse_held(sparse_held)
    # SHRINK CHECK BEFORE THE HOLD (PR #879 review, major). The hold empties the groups
    # on the skeleton's main, and the shrink detector reads the groups, so a 198-line
    # deletion of decisions.md there went unpaged. A held file is still at risk: the
    # rollback that ASK-1515 exists to catch can sit in the tree until someone lands it.
    refusals = shrink_refusals([f for fl in groups.values() for f in fl])
    if refusals:
        report_refusal(refusals)
        report_skipped(unclassified)
        report_unclassified_on_skeleton(unclassified)
        return
    clear_refusal_markers()
    # The claude-loss hold runs AFTER the shrink check, like the skeleton hold, so a held
    # rule-file deletion is still seen by the shrink detector (ASK-4386).
    groups = hold_skeleton_default_branch(groups)
    # A HELD TREE GETS ZERO WRITES (PR #957 review round 2, minor). hold_claude_losses
    # re-reads `git diff HEAD` on its own, so in an agent's tree it restored and
    # unstaged the agent's own `git rm .claude/...`. The agent owns that tree.
    if agent_tree() is not None:
        groups = hold_agent_tree(groups)
    else:
        groups = hold_claude_losses(groups)

    if not groups:
        clear_commit_refusal_marker()
        print("auto-commit: no committable changes")
        report_skipped(unclassified)
        report_unclassified_on_skeleton(unclassified)
        return

    print(f"auto-commit: {len(files)} files in {len(groups)} groups")
    committed = [commit_group(commit_type, message, group_files_list)
                 for (commit_type, message), group_files_list in groups.items()]
    if all(committed):
        clear_commit_refusal_marker()

    report_skipped(unclassified)
    report_unclassified_on_skeleton(unclassified)
    print("auto-commit: done")


# --- ASK-2824: a session exit must not kill a commit halfway ---------------------
#
# MEASURED 2026-10-22 with a probe Stop hook under Claude Code 2.1.307: in a one-shot
# `claude -p` session the async Stop hook got SIGTERM in the same second it started,
# and a hook that ignored TERM was killed outright about 2s later, when the CLI
# exited. A pre-commit here runs 35-150s, so every headless session in a checkout
# (launchd jobs, fleet workers) killed this hook mid-commit, after `git add`. That is
# the other way the group stayed staged, and no in-process handler can survive it.
# A child in its OWN session was not signalled and ran to the end, measured the same
# way. So the wiring passes --detach and the work runs there, its output in the log.
DETACH_FLAG = "--detach"
WORKER_ENV = "KIPI_AUTOCOMMIT_WORKER"


def spawn_detached():
    """Re-run this file in a new session; True if the worker started."""
    log = commit_log_path()
    try:
        out = open(log, "a", encoding="utf-8") if log else subprocess.DEVNULL
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__)],
                             cwd=PROJ_DIR, env=dict(os.environ, **{WORKER_ENV: "1"}),
                             stdin=subprocess.DEVNULL, stdout=out,
                             stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        print(f"auto-commit: could not detach ({e}); running in the foreground")
        return False
    print(f"auto-commit: running detached as pid {p.pid}; output in {log}")
    return True


if __name__ == "__main__":
    # `--system-state`: read paths on stdin, print the subset the FLEET SYNC may
    # commit unattended. This is the shared-classifier chokepoint for ASK-605 --
    # kipi-update.sh shells this instead of keeping a second list that drifts.
    # It commits nothing. Its one write is restore_held_claude: a .claude/ loss
    # the updater may not commit goes back to HEAD, or the instance never syncs
    # again (PR #738 round 1). With nothing held it touches no git state.
    if "--system-state" in sys.argv:
        lines = [ln.strip() for ln in sys.stdin if ln.strip()]
        # The updater feeds porcelain v1, where a staged rename is one line,
        # "old -> new". Both names count, or the rename's old half is invisible.
        names = [n for ln in lines for n in ln.split(" -> ")]
        held = held_claude_paths(names, os.getcwd())
        restore_held_claude(held, os.getcwd())
        held |= {ln for ln in lines if set(ln.split(" -> ")) & held}
        for path in system_state_paths(lines, held=held):
            print(path)
        sys.exit(0)
    if DETACH_FLAG in sys.argv and os.environ.get(WORKER_ENV) != "1" \
            and spawn_detached():
        sys.exit(0)
    try:
        main()
    except Exception as e:
        # Never block session exit
        print(f"auto-commit error: {e}", file=sys.stderr)
        sys.exit(0)
