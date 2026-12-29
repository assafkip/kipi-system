---
id: ASK-3829-r7-groups
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cut_groups.py
  - q-system/.q-system/tests/test_cut_groups.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cut_groups.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_cut_groups.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/cut_groups.py
  - q-system/.q-system/tests/test_cut_groups.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cut_groups.py.json
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_cut_groups.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T03:55:05Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

One function says which files of a too big change land together and in which order: code with its own test, what is needed first, no part over the limit unless a file cannot be cut. Part 1 of 3 of the cutter; cut-change.py plan and prove is the next order.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One function says which files of a too big change land together and in which order: code with its own test, what is needed first, no part over the limit unless a file cannot be cut. Part 1 of 3 of the cutter; cut-change.py plan and prove is the next order.
Readers: cut-change.py, in the next order
Writers: none found
Callers: cut-change.py, in the next order
Copies: the checkout the jobs run
Deliberate break: The dependency order is turned round; the test of what lands first has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_cut_groups.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
