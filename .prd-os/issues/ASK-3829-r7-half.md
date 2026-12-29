---
id: ASK-3829-r7-half
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cut-change.py
  - q-system/.q-system/tests/test_cut_apply.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_cut_apply.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_cut_apply.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T06:37:57Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

cut-change.py apply never commits a tree that a killed run left: a part is marked only when git has answered on its whole patch, and what has no mark is held. The texts it writes say that a part can hold a repair.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: cut-change.py apply never commits a tree that a killed run left: a part is marked only when git has answered on its whole patch, and what has no mark is held. The texts it writes say that a part can hold a repair.
Readers: people who read the parts
Writers: cut-change.py apply --go
Callers: an agent, when the project of a stuck change starts
Copies: the checkout the jobs run
Deliberate break: the mark is written before the patch is applied; the killed run has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_cut_apply.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
