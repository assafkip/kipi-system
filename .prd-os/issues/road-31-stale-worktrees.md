---
id: road-31-stale-worktrees
title: Every finished worktree is removed, and only when every byte in it is held elsewhere
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/worktree-reaper.py
  - q-system/.q-system/scripts/disk_janitor.py
  - q-system/.q-system/worktree-reaper.json
  - q-system/.q-system/problem-classes.json
  - q-system/.q-system/tests/test_worktree_reaper.py
  - q-system/.q-system/tests/test_worktree_reaper_census.py
  - q-system/.q-system/tests/test_disk_janitor_session_scratch.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_census.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_disk_janitor_session_scratch.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper.py
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py
  - python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_session_scratch.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-31-stale-worktrees.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py"
gate_lifecycle: regression
deliverables_count: 6
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-31 at=2026-12-23T11:58:48Z -->

# Every finished worktree is removed, and only when every byte in it is held elsewhere

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: over 7 days, every worktree that `git worktree list` prints in a registered repository has a line in each run (removed, or kept with a reason), 0 finished trees are older than 48 hours, and 0 removals lack a proof record.

Founder, voice, 2026-12-22 6:35 PM Pacific, verbatim: "Ensure that the work trees that are stale are continuously getting removed because that's what it's supposed to be doing."

### What happened

- `com.kipi.worktree-reaper` runs every 2 hours and looks only where a list of path patterns points (`roots` in `worktree-reaper.json`). 22 linked worktrees directly under `~/projects` matched none. The list was extended five times, so the class rule allows no sixth pattern.
- The janitor never saw the scratch folders of ended sessions, because their names changed.
- Two open drafts hold most of the build: 1503 (the janitor half) and 1505 (the reaper half). Both were stopped by a review with tools that ran the code. 1503 could delete work in four ways. 1505 had 1 blocker and 9 majors: an edit inside a submodule or a nested clone was not saved, and the tree still went. This issue is their home. Take that code. Do not start again.

### The list

- The trees come from `git worktree list --porcelain` in every registered repository and in every repository found beside it. Patterns stay only for folders git does not list, such as scratch.
- A repository that cannot be read is named in the output, and the run exits 1.

### The proof

One function decides, and both scripts call it: `every_byte_held_elsewhere(path)`. It returns held, or not held with the first thing that is not. A tree or folder goes only on held. All of these must be true:

- Every commit is on a remote, or in a bundle that `git bundle verify` accepted.
- Every changed, staged, untracked and ignored file is in a saved archive that was read back and compared byte for byte, or is the same bytes in the main checkout. A file staged one way and edited another is saved both ways.
- The same is true inside each submodule, nested clone and linked tree. One that cannot be read means not held.
- Each stash that was made in it is saved.
- The file list is taken again right before the remove. A difference means not held.
- Caches with a name in `CACHE_PARTS` are left out. A file that looks like a secret is never copied, so it keeps the tree, and the line says so.

An error anywhere in the proof means not held. There is no force option.

A locked tree, a tree a live process uses, one with a live lane mark and one with an open PR that still needs it are kept, with the reason.

The janitor also gets one row for OpenCode's tool output folder (`~/.local/share/opencode/tool-output`, 1.2 GB on 2026-12-22): files older than 24 hours that no process has open.

### Review

The first review of each PR here is the deletion review of `road-33-deletes-read-first`, done by hand until that issue lands: a seat with tools builds throwaway trees and tries to make the code lose a byte. Auto merge is not armed before it approves.

Shares `problem-classes.json` with `road-27-session-lanes`. The one that lands second takes main in and keeps both entries.

One mutant for each decision point, and each must turn a named test red: (1) a tree outside every pattern is not listed; (2) an edit in a submodule counts as held; (3) an edit in a nested clone counts as held; (4) a stash is ignored; (5) an ignored file only this tree has is ignored; (6) an archive that was not read back counts; (7) a file added after the proof is lost; (8) an error in the proof counts as held; (9) an unreadable repository exits 0.

RUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.worktree-reaper`, then `git worktree list` in each registered repository and the job's own log side by side: one line for each tree. Restore one removed tree from its archive and compare it.

Linear ticket: ASK-7790. Size: large.

Starts after: nothing. It is built in 1503 and 1505.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The list of trees comes from git in every registered repository, not from path patterns
- [ ] One proof function, used by the reaper and the janitor, and nothing is removed without its answer held
- [ ] Edits in submodules, nested clones, stashes and ignored files are part of the proof
- [ ] Every run prints one line for each tree, and a repository it cannot read fails the run
- [ ] Ended session scratch and OpenCode tool output are cleaned under the same proof
- [ ] One removed tree is restored from its archive and compared, byte for byte
