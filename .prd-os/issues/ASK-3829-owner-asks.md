---
id: ASK-3829-owner-asks
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - q-system/.q-system/scripts/test/test-worker-ready-json.sh
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - bash q-system/.q-system/scripts/test/test-worker-ready-json.sh
  - bash q-system/.q-system/scripts/test/test-worker-wip-liveness.sh
required_reviews: []
work_order: stated
run_step: "after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on names the mover of each PR that has a strike, and closes none that has one"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "On main pr-owner.py told Chief PR 1202 rework asked at 2026-12-30T18:04:18Z and closes it 48 hours later at the same head, while until PR 1975 no worker offered that PR. It closed Chief PR 1118 that way on 2026-12-30 17:10 PT."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T07:30:09Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

linear-worker.sh answers who goes next for one ticket's open PR from outside (--next-actor), and pr-owner.py asks it before its 48 hour clock closes a red PR on the worker's branch: a named mover means wait, a ticket the worker leaves alone closes as before, no answer holds. Proven by the tests test-pr-owner.py, test-pr-owner-contract.py and test-worker-ready-json.sh. Part 1 of 3 of structure step 9: the rework comment and its clock go in parts 2 and 3.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: linear-worker.sh answers who goes next for one ticket's open PR from outside (--next-actor), and pr-owner.py asks it before its 48 hour clock closes a red PR on the worker's branch: a named mover means wait, a ticket the worker leaves alone closes as before, no answer holds. Proven by the tests test-pr-owner.py, test-pr-owner-contract.py and test-worker-ready-json.sh. Part 1 of 3 of structure step 9: the rework comment and its clock go in parts 2 and 3.
Readers: searched next_actor, strikes, rework asked, close-requeue, READY_JSON, then code_ask.py by what it does; found next_actor (linear-worker.sh, the one answer, no way to ask it from outside), --ready-json (the pattern for a read-only question), ladder_owns (cap-ladder.py, asked by pr-owner already), worker_queue_states (pr-owner.py, reads which states the worker picks); missing: a read-only door to next_actor
Writers: none new: the question is read only
Callers: com.kipi.pr-owner, hourly, runs pr-owner.py; its decide() asks the worker for a red PR on sana/<id>
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the item worker_next_actor, a branch of pr-owner.py decide proven by the script test-pr-owner.py, is taken out: a red PR with a mover is closed again after 48 hours
Live check: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on names the mover of each PR that has a strike, and closes none that has one

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T07:51:31Z
Reason: lands in three parts, each under 300 lines

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'bash q-system/.q-system/scripts/test/test-worker-next-actor.sh']
- disallowed_files: []
- run_step: after the merge, a dry run of pr-owner.py on the live copy says for Chief PR 1202 who takes it, and names no 48 hour wait

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/scripts/test/test-worker-ready-json.sh']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'bash q-system/.q-system/scripts/test/test-worker-ready-json.sh']
- disallowed_files: []
- run_step: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on names the mover of each PR that has a strike, and closes none that has one

### 2026-12-31T08:12:25Z
Reason: the liveness suite reads the changed worker

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/scripts/test/test-worker-ready-json.sh']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'bash q-system/.q-system/scripts/test/test-worker-ready-json.sh']
- disallowed_files: []
- run_step: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on names the mover of each PR that has a strike, and closes none that has one

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/scripts/test/test-worker-ready-json.sh']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'bash q-system/.q-system/scripts/test/test-worker-ready-json.sh', 'bash q-system/.q-system/scripts/test/test-worker-wip-liveness.sh']
- disallowed_files: []
- run_step: after the merge, a dry run of pr-owner.py on the live copy with the clock 49 hours on names the mover of each PR that has a strike, and closes none that has one
