---
id: ASK-3829-capped-open-order
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/cap-states.json
  - q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py
  - python3 -m pytest -q q-system/.q-system/tests/test_cap_states.py -k 'approved_waits or test_every_'
required_reviews: []
work_order: stated
run_step: "python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T20:33:50Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A change that is approved at its head, green and not armed, whose order is still open and whose ticket is at its cap, takes the next rung of cap-ladder.py instead of standing still for good. The ladder asks spec-merge-gate.py once for such a ticket. Everything else stays a wait and spends no rung: checks that run, a second reader that is out, an armed change, a closed order, a gate that could not tell, a canceled ticket. When the rungs are used, the approved change is not closed: it stays open and the run is red. The order itself is closed by the worker's road_close; no second closer. Built-check: searched 'waits_on', 'waits on GitHub', 'work order' on origin/main; found approved_waits.py (names the wait), cap-ladder.py (skips it), pr-owner.py and stall-sweep.py (use it only to not close or to word a line, both stay right), spec-merge-gate.py (says if the order is open), linear-worker.sh (road_close closes it); missing: the ladder's question whether an order is open.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A change that is approved at its head, green and not armed, whose order is still open and whose ticket is at its cap, takes the next rung of cap-ladder.py instead of standing still for good. The ladder asks spec-merge-gate.py once for such a ticket. Everything else stays a wait and spends no rung: checks that run, a second reader that is out, an armed change, a closed order, a gate that could not tell, a canceled ticket. When the rungs are used, the approved change is not closed: it stays open and the run is red. The order itself is closed by the worker's road_close; no second closer. Built-check: searched 'waits_on', 'waits on GitHub', 'work order' on origin/main; found approved_waits.py (names the wait), cap-ladder.py (skips it), pr-owner.py and stall-sweep.py (use it only to not close or to word a line, both stay right), spec-merge-gate.py (says if the order is open), linear-worker.sh (road_close closes it); missing: the ladder's question whether an order is open.
Readers: kipi-dispatch.sh and linear-worker.sh read the cleared cap and take the ticket again
Writers: climb() in cap-ladder.py writes the rung, under the ladder's lock
Callers: cap-ladder.py main(), the two-hourly launchd job
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the wait is taken again without the question about the order; the two rung checks of case_an_open_order_is_no_wait have to go red.
Live check: python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
