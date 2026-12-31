---
id: ASK-3829-owner-asks-3
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - q-system/.q-system/terminal-states.json
  - q-system/.q-system/scripts/wait-has-consumer.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - python3 -m pytest -q q-system/.q-system/tests/test_wait_has_consumer.py
required_reviews: []
work_order: stated
run_step: "after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on gives the same answer for every PR as part 2 did"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "On part 2 the rework block of act() and worker_queue_states stand in pr-owner.py with no caller left for the block, about 90 lines."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T08:28:13Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

pr-owner.py holds no second answer to who goes next any more: the rework block of act(), its strikes and its own reading of the worker's queue states are gone, and for every red PR on a worker's branch it asks linear-worker.sh. A Triage ticket's PR takes the same way: the worker leaves it alone, so it closes after 96 quiet hours in place of 48. Proven by the tests test-pr-owner.py and test-pr-owner-contract.py. Part 3 of 3 of structure step 9.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: pr-owner.py holds no second answer to who goes next any more: the rework block of act(), its strikes and its own reading of the worker's queue states are gone, and for every red PR on a worker's branch it asks linear-worker.sh. A Triage ticket's PR takes the same way: the worker leaves it alone, so it closes after 96 quiet hours in place of 48. Proven by the tests test-pr-owner.py and test-pr-owner-contract.py. Part 3 of 3 of structure step 9.
Readers: searched strikes, _QUEUE_RE, worker_queue_states, ticket_note, note_write, then who reads the state file; found ticket_note and note_write (still used by the close), no reader of strikes outside pr-owner.py; missing: nothing, this only takes away
Writers: pr-owner.py writes one map less in its state file (strikes)
Callers: com.kipi.pr-owner, hourly, runs pr-owner.py; its decide() asks the worker for a red PR on sana/<id>
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the item worker_next_actor, a branch of pr-owner.py decide proven by the script test-pr-owner-contract.py, is taken out for a Triage ticket: its PR is closed at once and never waits
Live check: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on gives the same answer for every PR as part 2 did

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T08:40:20Z
Reason: the two minors of part 1 are repaired here

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/terminal-states.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on gives the same answer for every PR as part 2 did

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/wait-has-consumer.py', 'q-system/.q-system/tests/test_wait_has_consumer.py', 'q-system/.q-system/scripts/test/test-worker-ready-json.sh']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'python3 -m pytest -q q-system/.q-system/tests/test_wait_has_consumer.py', 'bash q-system/.q-system/scripts/test/test-worker-ready-json.sh', 'bash q-system/.q-system/scripts/test/test-worker-wip-liveness.sh']
- disallowed_files: []
- run_step: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on gives the same answer for every PR as part 2 did

### 2026-12-31T09:27:31Z
Reason: the two repairs went into part 2

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/wait-has-consumer.py', 'q-system/.q-system/tests/test_wait_has_consumer.py', 'q-system/.q-system/scripts/test/test-worker-ready-json.sh']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'python3 -m pytest -q q-system/.q-system/tests/test_wait_has_consumer.py', 'bash q-system/.q-system/scripts/test/test-worker-ready-json.sh', 'bash q-system/.q-system/scripts/test/test-worker-wip-liveness.sh']
- disallowed_files: []
- run_step: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on gives the same answer for every PR as part 2 did

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/scripts/wait-has-consumer.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'python3 -m pytest -q q-system/.q-system/tests/test_wait_has_consumer.py']
- disallowed_files: []
- run_step: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on gives the same answer for every PR as part 2 did
