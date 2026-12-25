# RCA: Finished worktrees stayed until the disk was nearly full

**Date:** 2026-12-24
**Trigger:** The reaper removed 3 finished trees and kept 147, about 13.3 GB, while the Data volume had 4 to 7 GB free.
**Surface-fix commit:** pending
**Structural-fix commit:** pending
**Ticket:** ASK-7562

## What happened

Merged worktrees waited 6 hours before removal, and a tree with an open PR was never removed at all. Finished work therefore stayed on disk until the disk floor stopped other jobs.

## Surface symptom

The 2026-12-24 run removed 3 trees and kept 147, about 13.3 GB, with 4 to 7 GB free.

## Surface root cause

`min_idle_hours` was 6, and `verdict()` returned a keep for every open PR. Both waits were applied even when the disk was almost full.

## Structural root cause

### Root cause #1: the waits assumed the disk had room
type: config

The waits were fixed values chosen when free space was plentiful. Nothing compared them with the disk, so the job kept the same pace when the disk was nearly full.

### Root cause #2: an open PR was treated as proof of live work
type: implicit-contract

The reaper never asked whether the tree was clean, pushed, idle and free of a live lane. It used the PR state as a blanket keep, with no test that a finished open-PR tree could be removed.

## Verification

`python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worktree_reaper.py` finished with `230 passed in 124.98s`. The tests cover each open-PR keep condition, a live and a dead worker claim for open and merged trees, a claim taken after the first read, the folder lock held through the last census and remove, a live guard file, the NO EXIT line for a live and an unreadable claim, the merged low-disk wait, the already-on-main wait and live/unreadable lane marks, receipt salvage, and the early return.

## Contributing factors

- The waits had no test tied to free space.
- The open-PR keep reason had no exit except closing or merging the PR.
- The job ran every 2 hours, so a disk could fall several GB between passes.

## Recurrence

<!-- rca-recurrence-skip -->

## Fixes shipped

- Surface fix: `min_idle_hours` is 1, and an open PR tree can go when it is clean, pushed, idle, ticketed, lane-free and proven. Pending commit.
- Structural fix: a merged PR waits 0 under `short_wait_below_gb`, already-on-main keeps 1 hour, and the job runs every 30 minutes with a full pass at most every 2 hours while the disk has room. Pending commit.

## Action items

- [x] Tie the merged wait to free space and keep the already-on-main guard. Owner: ASK-7562.
- [x] Cover each open-PR keep condition with a real-git test. Owner: ASK-7562.
- [ ] After merge, compare the next low-disk run's kept count and free space with the 2026-12-24 baseline. Owner: ASK-7562.

## Lessons

- A wait constant is a bet about disk headroom. Read free space before choosing it.
- A PR state is not a liveness signal. Ask whether the tree is clean, pushed and lane-free.
- A worker claim lives in the tree it holds, gitignored. Ask it before every removal, whatever the PR state.
- A keep reason needs an exit that can happen without waiting for a person.