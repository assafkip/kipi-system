---
id: ASK-3829-r4m-last-verdict
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/terminal-states.json
  - q-system/.q-system/scripts/test/test-worker-wip-liveness.sh
  - q-system/.q-system/tests/fixtures/road_world.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_last_verdict.py.json
  - q-system/.q-system/tests/test_worker_last_verdict.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py
required_reviews: []
work_order: stated
run_step: "proof.sh on main with the ticket graded: two readers, the second one refuses once"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T15:45:46Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The worker closes the order of a PR graded high only after the second reader's verdict: it waits by script with a limit of 45 minutes, closes on approval, repairs on refusal, and at the limit holds with the reason and the name of what asks again. A PR whose worker was killed while it waited is offered to the next run.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The worker closes the order of a PR graded high only after the second reader's verdict: it waits by script with a limit of 45 minutes, closes on approval, repairs on refusal, and at the limit holds with the reason and the name of what asks again. A PR whose worker was killed while it waited is offered to the next run.
Readers: linear-worker.sh wait_last_verdict reads the newest kipi/reviewer-approved status of the head; road_due reads the order at the head
Writers: pr-review-agent.sh and review-risk-lib.sh post the status; road_due writes its hourly mark under the state directory
Callers: linear-worker.sh, started by kipi-dispatch.sh and converge.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the scripts without the wait: the close is asked for while the second reader still reads, and is refused
Live check: proof.sh on main with the ticket graded: two readers, the second one refuses once

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T16:21:37Z
Reason: The liveness test makes its broken copy from the line this order rewrote; its anchor follows

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/tests/test_worker_last_verdict.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py']
- disallowed_files: []
- run_step: proof.sh on main with the ticket graded: two readers, the second one refuses once

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/tests/test_worker_last_verdict.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py']
- disallowed_files: []
- run_step: proof.sh on main with the ticket graded: two readers, the second one refuses once

### 2026-12-29T16:22:21Z
Reason: The new test runs longer than the 60 seconds GitHub gives a test that names no limit of its own

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/tests/test_worker_last_verdict.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py']
- disallowed_files: []
- run_step: proof.sh on main with the ticket graded: two readers, the second one refuses once

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_last_verdict.py.json', 'q-system/.q-system/tests/test_worker_last_verdict.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py']
- disallowed_files: []
- run_step: proof.sh on main with the ticket graded: two readers, the second one refuses once
