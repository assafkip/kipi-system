---
id: ASK-3829-one-tests-answer
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/ci-redrive.py
  - q-system/.q-system/scripts/approved_waits.py
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/ci_red.py
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/lane-watchdog.py
  - q-system/.q-system/scripts/pr-progress-watch.sh
  - q-system/.q-system/scripts/review-ci-state.py
  - q-system/.q-system/tests/test_road_wait_is_not_ci.py
  - q-system/.q-system/tests/test_review_ci_state.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/scripts/test_review_risk.py
  - q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
  - q-system/.q-system/scripts/test/test-review-cap-confirm-delta.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_road_wait_is_not_ci.py
  - python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - python3 q-system/.q-system/scripts/test_review_risk.py
  - bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
  - bash q-system/.q-system/scripts/test/test-review-cap-confirm-delta.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge the live light_ci_state and no_ci_here answer none for a real project without tests, with the road rows given"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "PR 1968 round 4: light_ci_state answers pass for a head whose only checks are the two skipped jobs of road.yml, run on 2026-12-30 as test_the_light_lane_of_the_reviewer[road.yml alone]."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T05:15:52Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A project whose only workflow is the road judge counts as a project without tests. Every script that asks 'did the tests pass on this head' or 'does this project have tests' uses one answer, so a small code change there is read by a model.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A project whose only workflow is the road judge counts as a project without tests. Every script that asks 'did the tests pass on this head' or 'does this project have tests' uses one answer, so a small code change there is read by a model.
Readers: searched statusCheckRollup, check-runs, pr checks, workflowName, actions/runs, then .github/workflows, ci_state, no_ci_here, is_not_ci; found ci-redrive.is_not_ci as the shared rule of what is no CI and approved_waits.ci_word as the shared word; missing: the road workflow's own jobs, and one answer for whether a project has tests
Writers: none: every place only reads
Callers: pr-review-agent.sh light lane, pr-owner.py, cap-ladder.py, stall-sweep.py, prepush-approved-head.py, linear-worker.sh through ci_word, review-redrive.py through failing_checks, wait-has-consumer.py through no_workflows
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: without the workflow test in is_road_check, and with a skipped job counted as a test, the road-alone cases go red
Live check: after the merge the live light_ci_state and no_ci_here answer none for a real project without tests, with the road rows given

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
