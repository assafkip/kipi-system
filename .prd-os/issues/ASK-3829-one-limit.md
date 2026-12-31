---
id: ASK-3829-one-limit
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/cap_states.py
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/merge-survival.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/spillover-linear-check.py
  - q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
  - q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
  - q-system/.q-system/scripts/test/test-worker-usage-brake.sh
  - q-system/.q-system/scripts/test/test_cap_ladder.py
  - q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh
  - bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_survival.py
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py
required_reviews: []
work_order: stated
run_step: "after the merge, cap_states.py limits on the live copy prints 3 3, and linear-worker.sh starts a dry run with it"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "On main at 9aa32e60c the number 3 for a ticket's attempts is typed in linear-worker.sh, cap-ladder.py and spillover-linear-check.py, the 3 review rounds in linear-worker.sh, cap-ladder.py and merge-survival.py, and the refusal of a too big PR names agent sana, which no job starts."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T05:02:51Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The attempts limit and the review-round limit stand in one place each, and the worker, the ladder, the spillover check and the survival report ask for them. The size door names linear-worker.sh, the script that cuts, and the cut's note takes the door's file list. Proven by the tests test-linear-worker-refusal-cut.sh, test-pr-review-light-lane.sh, test_merge_survival.py and test_cap_ladder_review_caps.py. Also the minor of PR 1975: the ladder reads an unread head with no checks or a red check that is not required, held by test_cap_ladder_no_same_head.py. Structure step 10 and the rest of step 1. Builder: Sana by hand, a few lines in seven existing files.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The attempts limit and the review-round limit stand in one place each, and the worker, the ladder, the spillover check and the survival report ask for them. The size door names linear-worker.sh, the script that cuts, and the cut's note takes the door's file list. Proven by the tests test-linear-worker-refusal-cut.sh, test-pr-review-light-lane.sh, test_merge_survival.py and test_cap_ladder_review_caps.py. Structure step 10 and the rest of step 1. Builder: Sana by hand, a few lines in seven existing files.
Readers: searched MAX_ATTEMPTS, REVIEW_MAX_ROUNDS, CAP_ROUNDS, DEFAULT_MAX, agent sana, numstat, then code_ask.py by what it does; found review-rounds.py DEFAULT_MAX (the round limit), change-size.py pr_door (the one size judge, it prints the largest files), cap_states.py (the module the worker and the ladder ask already); missing: one home for the attempts limit, and a door that measures a named commit
Writers: none: the limits are constants in the code, and no environment changes them
Callers: linear-worker.sh at its start and in cut_too_big; cap-ladder.py, merge-survival.py and spillover-linear-check.py at load; pr-review-agent.sh size_door
Copies: pr-review-agent.sh MAX_ROUNDS=3 stays typed: test_review_cap_bypass.py pins it so no shell can raise it; ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the item --head, a branch of change-size.py pr_door proven by the script test-linear-worker-refusal-cut.sh, is taken out: the door measures the checkout and not the refused commit, and the note names no file
Live check: after the merge, cap_states.py limits on the live copy prints 3 3, and linear-worker.sh starts a dry run with it

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T06:08:28Z
Reason: The minor of PR 1975 round 3 is repaired here, not on the approved head

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/merge-survival.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/spillover-linear-check.py', 'q-system/.q-system/scripts/test/test-linear-worker-refusal.sh', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_survival.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py']
- disallowed_files: []
- run_step: after the merge, cap_states.py limits on the live copy prints 3 3, and linear-worker.sh starts a dry run with it

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/merge-survival.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/spillover-linear-check.py', 'q-system/.q-system/scripts/test/test-linear-worker-refusal.sh', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py']
- required_checks: ['bash q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_survival.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py']
- disallowed_files: []
- run_step: after the merge, cap_states.py limits on the live copy prints 3 3, and linear-worker.sh starts a dry run with it

### 2026-12-31T06:33:13Z
Reason: CI: test-worker-usage-brake.sh runs a lone copy of the worker, which now asks cap_states.py

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/merge-survival.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/spillover-linear-check.py', 'q-system/.q-system/scripts/test/test-linear-worker-refusal.sh', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py']
- required_checks: ['bash q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_survival.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py']
- disallowed_files: []
- run_step: after the merge, cap_states.py limits on the live copy prints 3 3, and linear-worker.sh starts a dry run with it

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/merge-survival.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/spillover-linear-check.py', 'q-system/.q-system/scripts/test/test-linear-worker-refusal.sh', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'q-system/.q-system/scripts/test/test-worker-usage-brake.sh', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py']
- required_checks: ['bash q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_survival.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py']
- disallowed_files: []
- run_step: after the merge, cap_states.py limits on the live copy prints 3 3, and linear-worker.sh starts a dry run with it
