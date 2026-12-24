---
id: ASK-7973-tree-in-use
title: A review tree in use is waited for, never replaced
status: in-progress
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/test-review-root-and-lock.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-review-root-and-lock.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-review-root-and-lock.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-24T14:24:16Z -->

# A review tree in use is waited for, never replaced

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

A reviewer that finds the review tree of its PR in use waits for it and never reads the builder's own checkout instead.

1. A tree that comes free within 5 minutes is waited for and read.
2. A tree still held after that ends the run with 9, the code for a condition of the machine: no verdict, no round, and a line that says why.
3. Every other failure to make a tree keeps today's path.

## Work order

Outcome: A reviewer that finds the review tree of its PR in use waits for it and never reads the builder's own checkout instead. 1. A tree that comes free within 5 minutes is waited for and read. 2. A tree still held after that ends the run with 9, the code for a condition of the machine: no verdict, no round, and a line that says why. 3. Every other failure to make a tree keeps today's path.
Readers: linear-worker.sh and converge.sh read exit 9 as a condition of the machine: the head's start is released and the next run reviews it, review-risk-lib.sh starts a second reader that ended without a verdict one more time
Writers: acquire_wt_lock in pr-review-agent.sh stays the one writer of a review tree's lock
Callers: every start of pr-review-agent.sh on a commit that the repo has
Copies: none
Deliberate break: Each of these must turn test-review-root-and-lock.sh red: a tree in use is not waited for; the run gives up without waiting.
Live check: bash q-system/.q-system/scripts/test/test-review-root-and-lock.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A review tree in use is waited for, never replaced
