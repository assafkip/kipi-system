---
id: ASK-3829-red-after-approval
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/tests/test_worker_closes_order.py
  - q-system/.q-system/tests/test_worker_red_round.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_red_round.py.json
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - q-system/.q-system/scripts/test/test-worker-next-actor.sh
  - q-system/.q-system/scripts/test/test-worker-wip-liveness.sh
  - q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_worker_red_round.py
  - bash q-system/.q-system/scripts/test/test-worker-next-actor.sh
required_reviews: []
work_order: stated
run_step: "the cases red_after, red_aged, noans_fourth, red_stays and red_optional and proof.sh rerun on main"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T23:41:54Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An approved change whose required check then goes red gets a worker round, a new review and merges: next_actor in linear-worker.sh asks GitHub which required checks of the approved head are red and answers worker-red; the round's whole task is that check; a round that leaves the head as it was starts no review and costs one attempt, so it ends at the attempts cap that cap-ladder.py takes. A pending, missing, not required or unreadable check stays as today. Also: an approved change with an open order is offered once an hour only below the attempts cap, and the text for it names the order, not GitHub.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An approved change whose required check then goes red gets a worker round, a new review and merges: next_actor in linear-worker.sh asks GitHub which required checks of the approved head are red and answers worker-red; the round's whole task is that check; a round that leaves the head as it was starts no review and costs one attempt, so it ends at the attempts cap that cap-ladder.py takes. A pending, missing, not required or unreadable check stays as today. Also: an approved change with an open order is offered once an hour only below the attempts cap, and the text for it names the order, not GitHub.
Readers: searched ci_red.py, MAX_CONFLICT_ROUNDS, then ci_word, statusCheckRollup, --required; found ci-redrive.py (offers the ticket once per failure), ci_red.py and review-redrive.py (a red head is not reviewed), approved_waits.py ci_word (cap-ladder.py, stall-sweep.py and the pick), pr-owner.py (asks for rework after 48 hours), lane-watchdog.py (gh pr checks --required); missing: next_actor reads approved and armed as merged by GitHub and never asks for a red check. Every caller and what it does with the new answer: results/red-check/callers.md
Writers: linear-worker.sh next_actor is the one place that decides; the attempts ledger is written by attempts-ledger.py only
Callers: linear-worker.sh, started by kipi-dispatch.sh and converge.sh; ci-redrive.py offers the ticket
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the main loop without the worker-red branch at gate 10: the round arms and skips again, as before
Live check: the cases red_after, red_aged, noans_fourth, red_stays and red_optional and proof.sh rerun on main

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T00:17:18Z
Reason: the liveness test pins the line of wip_move_why that this order changes

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_worker_closes_order.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh', 'q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py', 'bash q-system/.q-system/scripts/test/test-worker-next-actor.sh']
- disallowed_files: []
- run_step: the cases red_after, red_aged, noans_fourth, red_stays and red_optional and proof.sh rerun on main

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_worker_closes_order.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py', 'bash q-system/.q-system/scripts/test/test-worker-next-actor.sh']
- disallowed_files: []
- run_step: the cases red_after, red_aged, noans_fourth, red_stays and red_optional and proof.sh rerun on main

### 2026-12-30T00:51:26Z
Reason: review round 1 of PR 1934: converge.sh called a red approved head done; both scripts ask the same function in pr-verdict-lib.sh

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_worker_closes_order.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py', 'bash q-system/.q-system/scripts/test/test-worker-next-actor.sh']
- disallowed_files: []
- run_step: the cases red_after, red_aged, noans_fourth, red_stays and red_optional and proof.sh rerun on main

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_worker_closes_order.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py', 'bash q-system/.q-system/scripts/test/test-worker-next-actor.sh']
- disallowed_files: []
- run_step: the cases red_after, red_aged, noans_fourth, red_stays and red_optional and proof.sh rerun on main

### 2026-12-30T03:21:17Z
Reason: the red round's tests get their own file: the shared one passed the 600 s limit of the capability gate

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_worker_closes_order.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py', 'bash q-system/.q-system/scripts/test/test-worker-next-actor.sh']
- disallowed_files: []
- run_step: the cases red_after, red_aged, noans_fourth, red_stays and red_optional and proof.sh rerun on main

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_worker_closes_order.py', 'q-system/.q-system/tests/test_worker_red_round.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_red_round.py.json', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_worker_red_round.py', 'bash q-system/.q-system/scripts/test/test-worker-next-actor.sh']
- disallowed_files: []
- run_step: the cases red_after, red_aged, noans_fourth, red_stays and red_optional and proof.sh rerun on main
