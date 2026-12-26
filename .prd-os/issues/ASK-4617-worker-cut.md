---
id: ASK-4617-worker-cut
title: The worker cuts a change that is built too big
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
  - q-system/.q-system/scripts/test/test-repo-preflight.sh
  - q-system/.q-system/terminal-states.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T22:14:57Z -->

# The worker cuts a change that is built too big

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

The fleet worker cuts a change that is built over 300 lines, so no big worker change ends without a next step. 1. linear-worker.sh counts the built change with change-size.py before it opens a PR. Over the limit it opens none, keeps the commits on the branch, and writes needs-scope with the sha, the count and the largest files. 2. A too big refusal of a worker's PR at the review door (exit 14 or a live refusal record) starts the same step: the PR is closed, its commits stay on the branch. 3. The branch gets main's tree on top without a force push, so the next run builds its part from main. 4. linear-dor-drafter.py is started for the ticket at once and at 03:00 as the backstop.

## Work order

Outcome: The fleet worker cuts a change that is built over 300 lines, so no big worker change ends without a next step. 1. linear-worker.sh counts the built change with change-size.py before it opens a PR. Over the limit it opens none, keeps the commits on the branch, and writes needs-scope with the sha, the count and the largest files. 2. A too big refusal of a worker's PR at the review door (exit 14 or a live refusal record) starts the same step: the PR is closed, its commits stay on the branch. 3. The branch gets main's tree on top without a force push, so the next run builds its part from main. 4. linear-dor-drafter.py is started for the ticket at once and at 03:00 as the backstop.
Readers: linear-dor-drafter.py reads needs-scope and the refusal note, linear-worker.sh reads the count of change-size.py --pr-door and the refusal record through review-rounds.py refused, converge.sh reads refused_no_pr, terminal-states.json names the stop and its next actor, read by test-terminal-states.sh
Writers: linear-sync.py writes the label, the note and the requeue, linear-worker.sh pushes the branch and closes the PR
Callers: kipi-dispatch.sh and converge.sh run linear-worker.sh
Copies: none found
Deliberate break: The count before the PR is made to answer fits for every size; test-linear-worker-refusal.sh has to go red.
Live check: bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The worker cuts a change that is built too big
