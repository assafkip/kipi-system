---
id: ASK-7444-no-verdict
title: A worker commit whose check got no verdict is tried again, with no rework and no attempt charged
status: in-progress
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-worker-build-route.sh
  - q-system/.q-system/scripts/test/test-worker-closed-head.sh
  - q-system/.q-system/scripts/test_pr_verify.py
  - q-system/output/rca/rca-ask7444-no-verdict-three-rounds-2026-12-24.md
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-build-route.sh
  - bash q-system/.q-system/scripts/test/test-worker-closed-head.sh
  - python3 q-system/.q-system/scripts/test_pr_verify.py
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-worker-build-route.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T13:43:53Z -->

# A worker commit whose check got no verdict is tried again, with no rework and no attempt charged

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

## Acceptance

A worker commit whose check ended with no verdict (verify.sh: COLLISION, and no other check red) is tried once more with the same edits. No verdict twice costs no paid rework pass and no attempt, and the edits stay in the tree for the next dispatch. A commit where any other check is red is a refusal as before.

## Work order

Outcome: A worker commit whose check ended with no verdict (verify.sh: COLLISION, and no other check red) is tried once more with the same edits. No verdict twice costs no paid rework pass and no attempt, and the edits stay in the tree for the next dispatch. A commit where any other check is red is a refusal as before.
Readers: linear-worker.sh reads COMMIT_COLLIDED at the rework pass, at the final refusal and at the no-PR charge, converge.sh reads env_halt from the attempts ledger and charges nothing
Writers: commit_runner_edits in linear-worker.sh is the only writer of COMMIT_COLLIDED; the loop over tickets clears it. hold_uncharged in linear-worker.sh is the only writer of env_halt and halted_pickup_noted in that loop
Callers: commit_runner_edits is called after the Bedrock build, after its rework pass, after a Codex build, after a timeout, and after the second runner and its stand-in
Copies: kipi update carries linear-worker.sh into the instances; the worker that runs is the dispatch checkout's
Deliberate break: without-the-change: with main's worker, cases C1 to C4 of test-worker-build-route.sh fail: the ended check gets a paid rework build and an attempt
Live check: bash q-system/.q-system/scripts/test/test-worker-build-route.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A worker commit whose check got no verdict is tried again, and costs no rework and no attempt
