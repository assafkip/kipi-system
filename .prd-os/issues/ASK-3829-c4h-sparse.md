---
id: ASK-3829-c4h-sparse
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
  - python3 -m pytest -q q-system/.q-system/tests/test_lean_tree.py -k test_every_index_writer_reads_hidden_paths
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_lean_tree.py -k test_every_index_writer_reads_hidden_paths"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T07:16:15Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The repair command that cut-change.py apply prints adds hidden paths too, and test_lean_tree is green on main again.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The repair command that cut-change.py apply prints adds hidden paths too, and test_lean_tree is green on main again.
Readers: an agent that repairs a part
Writers: cut-change.py apply
Callers: an agent, when the project of a stuck change starts
Copies: the checkout the jobs run
Deliberate break: the command without --sparse; both tests have to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_lean_tree.py -k test_every_index_writer_reads_hidden_paths

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
