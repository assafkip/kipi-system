---
id: ASK-3829-r7-resume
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
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T06:26:45Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A run of cut-change.py apply that dies half way goes on at the next run, and the texts it writes say that a part can hold a repair. The three minor findings of the review of the last part.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A run of cut-change.py apply that dies half way goes on at the next run, and the texts it writes say that a part can hold a repair. The three minor findings of the review of the last part.
Readers: people who read the parts
Writers: cut-change.py apply --go
Callers: an agent, when the project of a stuck change starts
Copies: the checkout the jobs run
Deliberate break: the mark is written after the branch is made again; the run that ended there has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_cut_apply.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
