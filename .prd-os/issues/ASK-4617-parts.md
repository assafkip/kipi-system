---
id: ASK-4617-parts
title: A ticket in parts: the next part is picked up without a person
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_ticket_parts.py.json
  - q-system/.q-system/scripts/exec_ticket_gate.py
  - q-system/.q-system/scripts/linear-not-done-reopen.py
  - q-system/.q-system/scripts/linear-sync.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-linear-worker-already-done.sh
  - q-system/.q-system/tests/test_ticket_parts.py
  - q-system/.q-system/scripts/ticket_step0.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_linear_not_done_reopen.py q-system/.q-system/tests/test_done_refuses_lessons.py
  - bash q-system/.q-system/scripts/test/test-linear-worker-already-done.sh
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_ticket_parts.py.json
  - q-system/.q-system/tests/test_ticket_parts.py
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T11:37:07Z -->

# A ticket in parts: the next part is picked up without a person

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A ticket whose Definition of Ready lists parts lands one part per worker run, and the next part is picked up without a person.
1. The parts are checkbox lines in the ticket's own Definition of Ready, read by exec_ticket_gate.py.
2. linear-worker.sh tells its runner, and the second runner, which one part this run builds, and the PR title says part N of M. Step 0 does not stop a ticket for the file its first part built.
3. linear-not-done-reopen.py ticks the part whose worker PR merged and moves the ticket back to Backlog. linear-sync.py done does the same for a part that already holds. The ticket stays Done only after the last part, and a landed part leaves no failed tries behind.
Not in this change: the drafter writes no parts yet, and the worker does not yet start the next part on a fresh tree.

## Work order

Outcome: A ticket whose Definition of Ready lists parts lands one part per worker run, and the next part is picked up without a person. 1. The parts are checkbox lines in the ticket's own Definition of Ready, read by exec_ticket_gate.py. 2. linear-worker.sh tells its runner, and the second runner, which one part this run builds, and the PR title says part N of M. Step 0 does not stop a ticket for the file its first part built. 3. linear-not-done-reopen.py ticks the part whose worker PR merged and moves the ticket back to Backlog. linear-sync.py done does the same for a part that already holds. The ticket stays Done only after the last part, and a landed part leaves no failed tries behind. Not in this change: the drafter writes no parts yet, and the worker does not yet start the next part on a fresh tree.
Readers: linear-worker.sh reads the parts through exec_ticket_gate.part_note and puts them in the build prompt and the second runner's prompt, linear-not-done-reopen.py and linear-sync.py done read them through exec_ticket_gate.land_part
Writers: linear-not-done-reopen.py and linear-sync.py done tick the lines; a session writes them until the drafter does in the next change
Callers: com.kipi.linear-not-done-reopen runs the reopen every hour, kipi-dispatch.sh and converge.sh run the worker
Copies: none found
Deliberate break: The parts check is taken out of decide() in linear-not-done-reopen.py; the test of the whole way has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A ticket in parts: the next part is picked up without a person
