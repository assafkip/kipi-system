---
id: ASK-3829-r7-prove
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cut-change.py
  - q-system/.q-system/scripts/cut_groups.py
  - q-system/.q-system/tests/test_cut_change.py
  - q-system/.q-system/tests/test_cut_groups.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py q-system/.q-system/tests/test_cut_groups.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T04:57:02Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

cut-change.py prove says whether the parts and the dropped pieces of a plan are together the original change, line for line. Four small faults of plan, found in the reviews of the first two parts, are repaired with it.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: cut-change.py prove says whether the parts and the dropped pieces of a plan are together the original change, line for line. Four small faults of plan, found in the reviews of the first two parts, are repaired with it.
Readers: the apply command of the next order
Writers: none found
Callers: an agent that cuts a change, and apply before it opens anything
Copies: the checkout the jobs run
Deliberate break: prove no longer compares the two trees; the lost line and the added line have to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
