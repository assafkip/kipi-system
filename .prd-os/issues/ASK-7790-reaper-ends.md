---
id: ASK-7790-reaper-ends
title: Low-disk alarms are dropped as "no consumer": worktree-reaper and dispatch disk-floor alerts never reach Sana's queue
status: closed
priority: p1
parent_prd: linear:ASK-7790
allowed_files:
  - q-system/.q-system/scripts/worktree-reaper.py
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/tests/test_worktree_reaper.py
  - q-system/.q-system/tests/test_worktree_reaper_census.py
  - q-system/.q-system/tests/test_worktree_reaper_git_state.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_git_state.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_git_state.py
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper.py -k "lock or keep or lane_mark or orphan"
  - python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py -k "unknown_name or conflict or autostash or moved or merged"
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_worktree_reaper_git_state.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_git_state.py.json
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_git_state.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7790 finding=linear-dor at=2026-12-26T22:27:13Z -->

# Low-disk alarms are dropped as "no consumer": worktree-reaper and dispatch disk-floor alerts never reach Sana's queue

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7790`

## Acceptance

No finished work tree is kept for good by what its own git folder holds, and nothing in it is lost. 1. Leftover files in that folder that no git operation owns no longer keep the tree: they are saved with it. 2. A git operation left half done keeps the tree for 24 hours without a write, then everything it holds is saved and the tree goes. 3. Every commit that only a file in that folder names (an autostash, a cherry-pick list, a bisect) comes back from the bundle in a fresh clone. 4. The wait, the lane mark check and the orphan step read the pull request's state as a value, never out of the reason text. Locks, the shorter wait and the trees held by name are part 2.

## Work order

Outcome: No finished work tree is kept for good by what its own git folder holds, and nothing in it is lost. 1. Leftover files in that folder that no git operation owns no longer keep the tree: they are saved with it. 2. A git operation left half done keeps the tree for 24 hours without a write, then everything it holds is saved and the tree goes. 3. Every commit that only a file in that folder names (an autostash, a cherry-pick list, a bisect) comes back from the bundle in a fresh clone. 4. The wait, the lane mark check and the orphan step read the pull request's state as a value, never out of the reason text. Locks, the shorter wait and the trees held by name are part 2.
Readers: disk_janitor.py reads the same save folder, linear-worker.sh reads the record of --salvage-only, the lead reads worktree-reaper-kept.txt
Writers: worktree-reaper.py stays the one remover of trees and the one writer of salvage.jsonl
Callers: com.kipi.worktree-reaper every 30 minutes, kipi-dispatch.sh under the disk floor, linear-worker.sh with --salvage-only
Copies: none found
Deliberate break: The commits named in saved files are no longer looked up; test_worktree_reaper_git_state.py has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_git_state.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Low-disk alarms are dropped as "no consumer": worktree-reaper and dispatch disk-floor alerts never reach Sana's queue

## Amendments

### 2026-12-26T21:12:59Z
Reason: verify refused: one pass of the three full test files takes 290 s, five do not fit its 1200 s. The checks are narrowed to the tests this change adds or touches; the full files run once here and on GitHub.

Before:
- allowed_files: ['q-system/.q-system/scripts/worktree-reaper.py', 'q-system/.q-system/worktree-reaper.json', 'q-system/.q-system/tests/test_worktree_reaper.py', 'q-system/.q-system/tests/test_worktree_reaper_census.py', 'q-system/.q-system/tests/test_worktree_reaper_ends.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_ends.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py q-system/.q-system/tests/test_worktree_reaper.py q-system/.q-system/tests/test_worktree_reaper_census.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py

After:
- allowed_files: ['q-system/.q-system/scripts/worktree-reaper.py', 'q-system/.q-system/worktree-reaper.json', 'q-system/.q-system/tests/test_worktree_reaper.py', 'q-system/.q-system/tests/test_worktree_reaper_census.py', 'q-system/.q-system/tests/test_worktree_reaper_ends.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_ends.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py', 'python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper.py -k "lock or keep or lane_mark"', 'python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py -k "unknown_name or conflict or closed or from_home"']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py

### 2026-12-26T21:41:56Z
Reason: GitHub was red: the new time constant had no row in hold-label-consumers.json. That file and its test join the order. The trees that hold work GitHub does not have are now held until the founder decides, not until a date.

Before:
- allowed_files: ['q-system/.q-system/scripts/worktree-reaper.py', 'q-system/.q-system/worktree-reaper.json', 'q-system/.q-system/tests/test_worktree_reaper.py', 'q-system/.q-system/tests/test_worktree_reaper_census.py', 'q-system/.q-system/tests/test_worktree_reaper_ends.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_ends.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py', 'python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper.py -k "lock or keep or lane_mark"', 'python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py -k "unknown_name or conflict or closed or from_home"']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py

After:
- allowed_files: ['q-system/.q-system/scripts/worktree-reaper.py', 'q-system/.q-system/worktree-reaper.json', 'q-system/.q-system/tests/test_worktree_reaper.py', 'q-system/.q-system/tests/test_worktree_reaper_census.py', 'q-system/.q-system/tests/test_worktree_reaper_ends.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_ends.py.json', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py', 'python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper.py -k "lock or keep or lane_mark"', 'python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py -k "unknown_name or conflict or closed or from_home"', 'python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py

### 2026-12-26T22:27:13Z
Reason: The review of 1778 found an autostash that was not saved, and decisions that read the reason text. With the repair the change passes 300 lines, so locks, the shorter wait and the held trees move to part 2.

Before:
- allowed_files: ['q-system/.q-system/scripts/worktree-reaper.py', 'q-system/.q-system/worktree-reaper.json', 'q-system/.q-system/tests/test_worktree_reaper.py', 'q-system/.q-system/tests/test_worktree_reaper_census.py', 'q-system/.q-system/tests/test_worktree_reaper_ends.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_ends.py.json', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py', 'python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper.py -k "lock or keep or lane_mark"', 'python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py -k "unknown_name or conflict or closed or from_home"', 'python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_ends.py

After:
- allowed_files: ['q-system/.q-system/scripts/worktree-reaper.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/tests/test_worktree_reaper.py', 'q-system/.q-system/tests/test_worktree_reaper_census.py', 'q-system/.q-system/tests/test_worktree_reaper_git_state.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_git_state.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_git_state.py', 'python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper.py -k "lock or keep or lane_mark or orphan"', 'python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py -k "unknown_name or conflict or autostash or moved or merged"', 'python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_git_state.py
