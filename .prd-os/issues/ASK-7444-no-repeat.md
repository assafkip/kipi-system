---
id: ASK-7444-no-repeat
title: A ticket is started again only for a new reason, and a refusal is not called a death
status: open
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - kipi-dispatch.sh
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/scripts/attempts-ledger.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-dispatch-liveness.sh
  - q-system/.q-system/scripts/test/test-worker-capped-pick.sh
  - q-system/.q-system/scripts/test/test-worker-next-actor.sh
  - q-system/.q-system/terminal-states.json
  - q-system/.q-system/scripts/test/test-repo-preflight.sh
  - q-system/.q-system/scripts/test/test-severity-floor.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-no-repeat.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_pick_reason.py.json
  - q-system/.q-system/scripts/pick_reason.py
  - q-system/.q-system/scripts/starts_per_ticket.py
  - q-system/.q-system/scripts/test/test-worker-no-repeat.sh
  - q-system/.q-system/tests/fixtures/pick-reason/night-2026-12-23.log
  - q-system/.q-system/tests/test_pick_reason.py
  - q-system/output/rca/rca-same-ticket-started-again-2026-12-24.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_pick_reason.py
  - bash q-system/.q-system/scripts/test/test-worker-no-repeat.sh
  - bash q-system/.q-system/scripts/test/test-dispatch-liveness.sh
  - bash q-system/.q-system/scripts/test/test-worker-capped-pick.sh
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-no-repeat.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_pick_reason.py.json
  - q-system/.q-system/scripts/pick_reason.py
  - q-system/.q-system/scripts/starts_per_ticket.py
  - q-system/.q-system/scripts/test/test-worker-no-repeat.sh
  - q-system/.q-system/tests/fixtures/pick-reason/night-2026-12-23.log
  - q-system/.q-system/tests/test_pick_reason.py
  - q-system/output/rca/rca-same-ticket-started-again-2026-12-24.md
run_step: "python3 q-system/.q-system/scripts/starts_per_ticket.py --since 2026-12-24T06:00Z --until 2026-12-24T16:00Z --rule"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T20:58:16Z -->

# A ticket is started again only for a new reason, and a refusal is not called a death

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

## Acceptance

A build starts on a ticket only when something changed since its last start, and the pick line and the start line name the change. With no change the ticket waits for the actor that makes one, or goes to cap-ladder.py at once. Every hold ends by code. A run that refuses within ten seconds is logged as refused and pages nobody. Replay of the night of 2026-12-23: 129 starts before, 121 with the rule. It does not reach 1.3 per ticket: 41 repeats answer a new review.

## Work order

Outcome: A build starts on a ticket only when something changed since its last start, and the pick line and the start line name the change. With no change the ticket waits for the actor that makes one, or goes to cap-ladder.py at once. Every hold ends by code. A run that refuses within ten seconds is logged as refused and pages nobody. Replay of the night of 2026-12-23: 129 starts before, 121 with the rule. It does not reach 1.3 per ticket: 41 repeats answer a new review.
Readers: linear-worker.sh asks pick_reason.py once per pick, right after next_actor, starts_per_ticket.py --rule replays a night through the same function, cap-ladder.py takes the ticket whose attempts were spent by the rule
Writers: attempts-ledger.py stays the one writer of the attempts file; last_start is one more key in a ticket's row
Callers: linear-worker.sh in the dry pick and in the apply run, kipi-dispatch.sh in its liveness check
Copies: the dispatch checkout follows main by itself, the fleet sync carries the scripts into each instance
Deliberate break: the old rule, which lets every start through, turns test_pick_reason.py red; main's worker turns the no-repeat cases of test-worker-no-repeat.sh red
Live check: python3 q-system/.q-system/scripts/starts_per_ticket.py --since 2026-12-24T06:00Z --until 2026-12-24T16:00Z --rule

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A ticket is started again only for a new reason, and a refusal is not called a death
