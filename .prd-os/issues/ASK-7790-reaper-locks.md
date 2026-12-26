---
id: ASK-7790-reaper-locks
title: Low-disk alarms are dropped as "no consumer": worktree-reaper and dispatch disk-floor alerts never reach Sana's queue
status: in-progress
priority: p1
parent_prd: linear:ASK-7790
allowed_files:
  - q-system/.q-system/scripts/worktree-reaper.py
  - q-system/.q-system/worktree-reaper.json
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/tests/test_worktree_reaper.py
  - q-system/.q-system/tests/test_worktree_reaper_ends.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_ends.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper.py -k "lock or keep or lane_mark or merged"
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py -k "closed or merged"
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_worktree_reaper_ends.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_ends.py.json
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7790 finding=linear-dor at=2026-12-26T22:35:33Z -->

# Low-disk alarms are dropped as "no consumer": worktree-reaper and dispatch disk-floor alerts never reach Sana's queue

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7790`

## Acceptance

A finished work tree is gone within one hour after its ticket closes or its change merges. 1. A git worktree lock ends when its ticket closes, when its PR merges or closes, or after one day. 2. A tree of a closed ticket or a merged PR waits 30 minutes without a write, also when it is dirty or on main. 3. A live or unreadable lane mark holds every tree. 4. The five trees of ended lanes that hold work GitHub does not have are held by name until the founder decides, never until a date. 5. The job no longer skips passes for 2 hours when the disk has room. 6. The temp copy of a second builder has an end in the report.

## Work order

Outcome: A finished work tree is gone within one hour after its ticket closes or its change merges. 1. A git worktree lock ends when its ticket closes, when its PR merges or closes, or after one day. 2. A tree of a closed ticket or a merged PR waits 30 minutes without a write, also when it is dirty or on main. 3. A live or unreadable lane mark holds every tree. 4. The five trees of ended lanes that hold work GitHub does not have are held by name until the founder decides, never until a date. 5. The job no longer skips passes for 2 hours when the disk has room. 6. The temp copy of a second builder has an end in the report.
Readers: disk_janitor.py reads the same save folder, linear-worker.sh reads the record of --salvage-only, the lead reads worktree-reaper-kept.txt
Writers: worktree-reaper.py stays the one remover of trees and the one writer of salvage.jsonl
Callers: com.kipi.worktree-reaper every 30 minutes, kipi-dispatch.sh under the disk floor, linear-worker.sh with --salvage-only
Copies: none found
Deliberate break: The lane mark check is taken out; test_worktree_reaper_ends.py has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Low-disk alarms are dropped as "no consumer": worktree-reaper and dispatch disk-floor alerts never reach Sana's queue
