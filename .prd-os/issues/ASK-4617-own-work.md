---
id: ASK-4617-own-work
title: Unmerged work keeps a ticket out of Done
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-linear-worker-already-done.sh
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/bedrock_review.py
  - q-system/.q-system/tests/test_no_real_aws_in_tests.py
  - q-system/.q-system/problem-classes.json
  - q-system/.q-system/scripts/own_work_check.py
  - q-system/.q-system/tests/test_own_work_check.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_own_work_check.py q-system/.q-system/tests/test_no_real_aws_in_tests.py
  - bash q-system/.q-system/scripts/test/test-linear-worker-already-done.sh
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/own_work_check.py
  - q-system/.q-system/tests/test_own_work_check.py
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_own_work_check.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-27T04:51:12Z -->

# Unmerged work keeps a ticket out of Done

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A ticket with unmerged work of its own is not closed as already done, and a dead Bedrock account names its cause. 1. own_work_check.py, called by already_done_exit in linear-worker.sh, refuses the close when a branch of the ticket holds product changes that never merged, or a tree of the ticket holds uncommitted ones, or it cannot tell. 2. A squash-merged branch, a branch with records only and a branch whose PR was closed at its head do not refuse. 3. fleet-run.sh and bedrock_review.py pass on the stderr of model_route.py bedrock. 4. test_only_the_two_known_aws_doors_exist finds a third Bedrock door in any folder and any spelling. Measured: of 114 tickets closed as already done, 6 have such work today, ASK-7747 among them.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A ticket with unmerged work of its own is not closed as already done, and a dead Bedrock account names its cause. 1. own_work_check.py, called by already_done_exit in linear-worker.sh, refuses the close when a branch of the ticket holds product changes that never merged, or a tree of the ticket holds uncommitted ones, or it cannot tell. 2. A squash-merged branch, a branch with records only and a branch whose PR was closed at its head do not refuse. 3. fleet-run.sh and bedrock_review.py pass on the stderr of model_route.py bedrock. 4. test_only_the_two_known_aws_doors_exist finds a third Bedrock door in any folder and any spelling. Measured: of 114 tickets closed as already done, 6 have such work today, ASK-7747 among them.
Readers: already_done_exit in linear-worker.sh reads the exit code and the one line of own_work_check.py
Writers: own_work_check.py writes nothing; linear-sync.py done moves the ticket after it
Callers: linear-worker.sh already_done_exit; fleet-run.sh build and review call bedrock_env; bedrock_review.py review and probe call _bedrock
Copies: none found
Deliberate break: The call of own_work_check.py in already_done_exit is taken out; run 1b of the worker suite has to go red with a ticket in Done.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_own_work_check.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Unmerged work keeps a ticket out of Done
