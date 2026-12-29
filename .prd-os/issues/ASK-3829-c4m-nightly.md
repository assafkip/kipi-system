---
id: ASK-3829-c4m-nightly
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - .github/workflows/gates.yml
  - q-system/.q-system/scripts/gates-red-filer.py
  - q-system/.q-system/tests/test_gates_red_filer.py
  - q-system/.q-system/tests/test_gates_workflow.py
  - q-system/.q-system/scripts/gate_parts.py
  - q-system/.q-system/scripts/test_gate_parts.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_workflow.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_red_filer.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_gate_parts.py
required_reviews: []
work_order: stated
new_files: []
run_step: "gh workflow run gates.yml on main ends in under 30 minutes and the join names every declared test"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T12:32:19Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The nightly full run ends in under 30 minutes: the declared tests run in the parts of one plan, the two pytest directories in six parts, and the join is red for a part that left nothing. Every test that ran before still runs, with the same commands and environment. report-red follows every end that is not wholly green, report-green only a run in which every part ran and passed.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The nightly full run ends in under 30 minutes: the declared tests run in the parts of one plan, the two pytest directories in six parts, and the join is red for a part that left nothing. Every test that ran before still runs, with the same commands and environment. report-red follows every end that is not wholly green, report-green only a run in which every part ran and passed.
Readers: gates-red-filer.py reads the jobs by name, fleet-health-daily.py the issues it files
Writers: none
Callers: the schedule at 09:15 UTC and workflow_dispatch
Copies: none: the workflow runs only in kipi-system
Deliberate break: One number is taken out of the matrix of the directory parts; the test that counts the parts has to go red.
Live check: gh workflow run gates.yml on main ends in under 30 minutes and the join names every declared test

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T12:51:48Z
Reason: The problem-class gate placed the commit in C11 by one word; the ledger entry it asks for

Before:
- allowed_files: ['.github/workflows/gates.yml', 'q-system/.q-system/scripts/gates-red-filer.py', 'q-system/.q-system/tests/test_gates_red_filer.py', 'q-system/.q-system/tests/test_gates_workflow.py', 'q-system/.q-system/scripts/gate_parts.py', 'q-system/.q-system/scripts/test_gate_parts.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_workflow.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_red_filer.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_gate_parts.py']
- disallowed_files: []
- run_step: gh workflow run gates.yml on main ends in under 30 minutes and the join names every declared test

After:
- allowed_files: ['.github/workflows/gates.yml', 'q-system/.q-system/scripts/gates-red-filer.py', 'q-system/.q-system/tests/test_gates_red_filer.py', 'q-system/.q-system/tests/test_gates_workflow.py', 'q-system/.q-system/scripts/gate_parts.py', 'q-system/.q-system/scripts/test_gate_parts.py', 'q-system/.q-system/problem-classes.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_workflow.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_red_filer.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_gate_parts.py']
- disallowed_files: []
- run_step: gh workflow run gates.yml on main ends in under 30 minutes and the join names every declared test

### 2026-12-29T12:53:31Z
Reason: The ledger entry goes into the follow-up; this order is the approved commit again

Before:
- allowed_files: ['.github/workflows/gates.yml', 'q-system/.q-system/scripts/gates-red-filer.py', 'q-system/.q-system/tests/test_gates_red_filer.py', 'q-system/.q-system/tests/test_gates_workflow.py', 'q-system/.q-system/scripts/gate_parts.py', 'q-system/.q-system/scripts/test_gate_parts.py', 'q-system/.q-system/problem-classes.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_workflow.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_red_filer.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_gate_parts.py']
- disallowed_files: []
- run_step: gh workflow run gates.yml on main ends in under 30 minutes and the join names every declared test

After:
- allowed_files: ['.github/workflows/gates.yml', 'q-system/.q-system/scripts/gates-red-filer.py', 'q-system/.q-system/tests/test_gates_red_filer.py', 'q-system/.q-system/tests/test_gates_workflow.py', 'q-system/.q-system/scripts/gate_parts.py', 'q-system/.q-system/scripts/test_gate_parts.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_workflow.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_red_filer.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_gate_parts.py']
- disallowed_files: []
- run_step: gh workflow run gates.yml on main ends in under 30 minutes and the join names every declared test
