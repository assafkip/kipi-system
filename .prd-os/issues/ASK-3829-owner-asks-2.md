---
id: ASK-3829-owner-asks-2
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/wait-has-consumer.py
  - q-system/.q-system/tests/test_wait_has_consumer.py
  - q-system/.q-system/scripts/test/test-worker-ready-json.sh
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - python3 -m pytest -q q-system/.q-system/tests/test_wait_has_consumer.py
  - bash q-system/.q-system/scripts/test/test-worker-ready-json.sh
required_reviews: []
work_order: stated
run_step: "after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on names a mover for each red PR on a worker branch and asks no rework"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "A dry run of part 1 on 2026-12-31 with the clock 49 hours on still asks a rework of its own for a red PR that has no strike yet, beside the mover linear-worker.sh names."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T08:06:56Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

pr-owner.py asks no rework and runs no 48 hour clock any more for a red PR on the worker's branch: a mover that linear-worker.sh names means wait, no answer holds, and a ticket the worker leaves alone closes after 96 quiet hours. Proven by the tests test-pr-owner.py and test-pr-owner-contract.py. A hold that its own window ends is a mover, never a close, and wait-has-consumer.py names the mover. Part 2 of 3 of structure step 9; part 3 deletes the code nobody calls then.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: pr-owner.py asks no rework and runs no 48 hour clock any more for a red PR on the worker's branch: a mover that linear-worker.sh names means wait, no answer holds, and a ticket the worker leaves alone closes after 96 quiet hours. Proven by the tests test-pr-owner.py and test-pr-owner-contract.py. A hold that its own window ends is a mover, never a close, and wait-has-consumer.py names the mover. Part 2 of 3 of structure step 9; part 3 deletes the code nobody calls then.
Readers: searched worker_next_actor, rework, strikes, rework asked, then who else asks a worker for a rework; found worker_next_actor (pr-owner.py, part 1), next_actor (linear-worker.sh), review-redrive.py and ci-redrive.py, which act on what next_actor names; missing: nothing, this takes a second answer away
Writers: pr-owner.py writes no rework comment, no requeue for one and no strike any more
Callers: com.kipi.pr-owner, hourly, runs pr-owner.py; its decide() asks the worker for a red PR on sana/<id>
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the item quiet < 2 * AGE_S, a branch of pr-owner.py decide proven by the script test-pr-owner.py, is made always false: a held ticket's PR is closed at 95 hours
Live check: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on names a mover for each red PR on a worker branch and asks no rework

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T09:11:14Z
Reason: round 1: a short hold is a mover, and its reader names it

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on names a mover for each red PR on a worker branch and asks no rework

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/wait-has-consumer.py', 'q-system/.q-system/tests/test_wait_has_consumer.py', 'q-system/.q-system/scripts/test/test-worker-ready-json.sh']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'python3 -m pytest -q q-system/.q-system/tests/test_wait_has_consumer.py', 'bash q-system/.q-system/scripts/test/test-worker-ready-json.sh']
- disallowed_files: []
- run_step: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on names a mover for each red PR on a worker branch and asks no rework
