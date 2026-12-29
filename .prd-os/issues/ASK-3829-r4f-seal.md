---
id: ASK-3829-r4f-seal
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-worker-road.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-road.sh.json
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/terminal-states.json
  - q-system/.q-system/scripts/test/test-severity-floor.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-road.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "from the jobs' copy, the worker log of an approved kipi-system PR shows the line road seal passed, and the order reads closed at the PR's head"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T00:35:57Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The worker closes the order of an approved PR before auto merge. It calls prd_road.py seal and follows each answer: sealed is pushed, a refusal is charged once per head and goes back to the builder with its reason, a machine fault or a missing step holds the PR and costs no attempt, a light approval gets one full read, a missing verify is run. After the push it waits for the reviewer floor's own status, lets the reviewer carry the approval onto the sealed head, and arms auto merge. Off keeps today's path. Report tries the seal, logs a failure and arms as today.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The worker closes the order of an approved PR before auto merge. It calls prd_road.py seal and follows each answer: sealed is pushed, a refusal is charged once per head and goes back to the builder with its reason, a machine fault or a missing step holds the PR and costs no attempt, a light approval gets one full read, a missing verify is run. After the push it waits for the reviewer floor's own status, lets the reviewer carry the approval onto the sealed head, and arms auto merge. Off keeps today's path. Report tries the seal, logs a failure and arms as today.
Readers: pr-review-agent.sh carries the approval onto the sealed head; spec-merge-gate.py --road reads the closed order; converge.sh reads the arm record
Writers: issue_runner.py close writes the receipt and the closed order, through prd_road.py seal; linear-worker.sh pushes them
Callers: kipi-dispatch.sh runs converge.sh, which runs linear-worker.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the worker arms auto merge right after the approval, as on main today; the seal cases of test-worker-road.sh have to go red.
Live check: from the jobs' copy, the worker log of an approved kipi-system PR shows the line road seal passed, and the order reads closed at the PR's head

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
