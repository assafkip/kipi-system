---
id: ASK-3829-r7-cut
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cut-change.py
  - q-system/.q-system/tests/test_cut_change.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cut_change.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/cut-change.py
  - q-system/.q-system/tests/test_cut_change.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cut_change.py.json
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T03:33:03Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

One command plans how a change over 300 counted lines is cut into parts, and a second one proves that the parts and the dropped pieces together are the original change, line for line. Part 1 of 2: plan and prove. The apply command that opens the parts is the next order.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One command plans how a change over 300 counted lines is cut into parts, and a second one proves that the parts and the dropped pieces together are the original change, line for line. Part 1 of 2: plan and prove. The apply command that opens the parts is the next order.
Readers: the apply command of the next order, cap-ladder.py, in the step after it
Writers: cut-change.py writes its plan folder under ~/.local/state/kipi/cuts
Callers: an agent that cuts a change, by hand until the ladder calls it
Copies: the checkout the jobs run
Deliberate break: prove no longer compares the two trees; the lost line and the added line have to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
