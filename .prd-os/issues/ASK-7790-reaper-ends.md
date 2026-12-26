---
id: ASK-7790-reaper-ends
title: Low-disk alarms are dropped as "no consumer": worktree-reaper and dispatch disk-floor alerts never reach Sana's queue
status: in-progress
priority: p1
parent_prd: linear:ASK-7790
allowed_files:
  - q-system/.q-system/scripts/worktree-reaper.py
  - q-system/.q-system/worktree-reaper.json
  - q-system/.q-system/tests/test_worktree_reaper.py
  - q-system/.q-system/tests/test_worktree_reaper_census.py
  - q-system/.q-system/tests/test_worktree_reaper_ends.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_ends.py.json
  - q-system/.q-system/hold-label-consumers.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper.py -k "lock or keep or lane_mark"
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py -k "unknown_name or conflict or closed or from_home"
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_worktree_reaper_ends.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_ends.py.json
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7790 finding=linear-dor at=2026-12-26T21:41:22Z -->

# Low-disk alarms are dropped as "no consumer": worktree-reaper and dispatch disk-floor alerts never reach Sana's queue

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7790`

## Acceptance

A finished work tree is gone within about an hour after its ticket closes or its change merges, and every keep reason of today has an end. 1. Leftover files in a tree's own git folder that no git operation owns no longer keep the tree: they are saved with it. 2. A git operation left half done keeps the tree for 24 hours without a write, then everything it holds is saved and the tree goes. 3. A git worktree lock holds while its ticket has a live lane mark, or until the ticket closes, the PR merges or closes, or the lock is one day old. 4. The five trees of ended lanes that hold work GitHub does not have are held by name until the founder decides, never until a date. 5. A tree of a closed ticket or a merged PR waits 30 minutes without a write, and the job no longer skips a pass because the disk has room.

## Work order

Outcome: A finished work tree is gone within about an hour after its ticket closes or its change merges, and every keep reason of today has an end. 1. Leftover files in a tree's own git folder that no git operation owns no longer keep the tree: they are saved with it. 2. A git operation left half done keeps the tree for 24 hours without a write, then everything it holds is saved and the tree goes. 3. A git worktree lock holds while its ticket has a live lane mark, or until the ticket closes, the PR merges or closes, or the lock is one day old. 4. The five trees of ended lanes that hold work GitHub does not have are held by name until the founder decides, never until a date. 5. A tree of a closed ticket or a merged PR waits 30 minutes without a write, and the job no longer skips a pass because the disk has room.
Readers: disk_janitor.py reads the same save folder, linear-worker.sh reads the record of --salvage-only, the lead reads worktree-reaper-kept.txt
Writers: worktree-reaper.py stays the one remover of trees and the one writer of salvage.jsonl
Callers: com.kipi.worktree-reaper every 30 minutes, kipi-dispatch.sh under the disk floor, linear-worker.sh with --salvage-only
Copies: none found
Deliberate break: The save of the git folder's leftover files is taken out; test_worktree_reaper_ends.py has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Low-disk alarms are dropped as "no consumer": worktree-reaper and dispatch disk-floor alerts never reach Sana's queue
