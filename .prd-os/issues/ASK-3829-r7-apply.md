---
id: ASK-3829-r7-apply
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cut-change.py
  - q-system/.q-system/scripts/cut_groups.py
  - q-system/.q-system/tests/test_cut_change.py
  - q-system/.q-system/tests/test_cut_apply.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cut_apply.py.json
  - q-system/.q-system/tests/test_cut_groups.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_cut_apply.py q-system/.q-system/tests/test_cut_change.py q-system/.q-system/tests/test_cut_groups.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_cut_apply.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cut_apply.py.json
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_cut_apply.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T05:31:36Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

One command opens every part of a planned and proved change once: branch, tree, order and pull request, and closes the original when all are open. The last part of the cutter. Without --go it opens nothing. Founder 2026-12-28: it runs on no stuck change before that change's project starts. Two minor faults that the review of the third part found are repaired with it.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One command opens every part of a planned and proved change once: branch, tree, order and pull request, and closes the original when all are open. The last part of the cutter. Without --go it opens nothing. Founder 2026-12-28: it runs on no stuck change before that change's project starts. Two minor faults that the review of the third part found are repaired with it.
Readers: cap-ladder.py, in a later order
Writers: cut-change.py apply --go: branches, trees, pull requests
Callers: an agent, when the project of a stuck change starts
Copies: the checkout the jobs run
Deliberate break: apply no longer looks for an open pull request first; the second run has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_cut_apply.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
