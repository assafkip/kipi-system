---
id: ASK-7973-wake
title: The end of a worker run wakes the cap ladder
status: in-progress
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/test-converge-removes-tree.sh
  - q-system/.q-system/scripts/test/test-disk-floor-followups.sh
  - q-system/.q-system/scripts/test/test-review-chain.sh
  - q-system/.q-system/tests/test_prepush_approved_head.py
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-converge-removes-tree.sh
  - bash q-system/.q-system/scripts/test/test-disk-floor-followups.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-converge-removes-tree.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-24T15:15:48Z -->

# The end of a worker run wakes the cap ladder

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

The end of a worker run wakes the cap ladder, so a repair that waited for that run does not wait for the ladder's two-hour clock.

1. On every way out, converge.sh calls `cap-ladder.py --wake <ticket> --if-waiting --why "converge ended rc <n>"` once, after its own process has left the process list.
2. A ladder that has no --wake yet is left alone.
3. The worker names a review tree that another review holds, instead of blaming the reviewer's runner (a note of the review of PR 1682).

## Work order

Outcome: The end of a worker run wakes the cap ladder, so a repair that waited for that run does not wait for the ladder's two-hour clock. 1. On every way out, converge.sh calls `cap-ladder.py --wake <ticket> --if-waiting --why "converge ended rc <n>"` once, after its own process has left the process list. 2. A ladder that has no --wake yet is left alone. 3. The worker names a review tree that another review holds, instead of blaming the reviewer's runner (a note of the review of PR 1682).
Readers: cap-ladder.py --wake (branch sana/ask-7786-side-by-side) reads the call; it starts nothing when it was not turned away from that ticket
Writers: converge.sh stays the one writer of its log; the ladder's line goes to the same log
Callers: kipi-dispatch.sh and `kipi converge` start converge.sh; every worker run goes through it
Copies: none
Deliberate break: Each of these must turn a test red: the ladder is woken while the run is alive; a ladder without --wake is called; a held review tree is not named.
Live check: bash q-system/.q-system/scripts/test/test-converge-removes-tree.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The end of a worker run wakes the cap ladder
