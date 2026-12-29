---
id: ASK-3829-r7-cut
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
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

One command plans how a change over 300 counted lines is cut into parts: what main has is dropped with the commit, the rest is written as patches in landing order, and what cannot get under the limit is named. The proof that no line is lost, and apply, are the next orders.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One command plans how a change over 300 counted lines is cut into parts: what main has is dropped with the commit, the rest is written as patches in landing order, and what cannot get under the limit is named. The proof that no line is lost, and apply, are the next orders.
Readers: the apply command of the next order, cap-ladder.py, in the step after it
Writers: cut-change.py writes its plan folder under ~/.local/state/kipi/cuts
Callers: an agent that cuts a change, by hand until the ladder calls it
Copies: the checkout the jobs run
Deliberate break: a part over the limit is called ready; the test of the hand cut has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T04:40:03Z
Reason: The repairs of the first two reads do not fit under 300 lines beside prove. prove moves to its own order, this one is plan.

Before:
- allowed_files: ['q-system/.q-system/scripts/cut-change.py', 'q-system/.q-system/tests/test_cut_change.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cut_change.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py

After:
- allowed_files: ['q-system/.q-system/scripts/cut-change.py', 'q-system/.q-system/tests/test_cut_change.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cut_change.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_cut_change.py
