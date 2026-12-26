---
id: ASK-4617-parts-writer
title: Part 2 of 3: the drafter writes the parts and the worker starts the next one from main
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/exec_ticket_gate.py
  - q-system/.q-system/scripts/linear-dor-drafter.py
  - q-system/.q-system/scripts/linear-not-done-reopen.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/tests/test_ticket_parts.py
  - q-system/.q-system/scripts/test/test-linear-worker-already-done.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_linear_not_done_reopen.py q-system/.q-system/tests/test_done_refuses_lessons.py
  - python3 q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py
  - bash q-system/.q-system/scripts/test/test-linear-worker-already-done.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T13:46:56Z -->

# Part 2 of 3: the drafter writes the parts and the worker starts the next one from main

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A ticket too big for one PR gets its part lines from the drafter, and the worker starts each next part from main.
1. linear-dor-drafter.py writes the part lines when the change does not fit one PR, refuses a Parts bullet without a part line, and a redraft never loses a landed part.
2. A ticket that cannot be cut stops after the drafter's 3 tries with the cause and the next actor, agent sana, on the ticket.
3. linear-worker.sh starts the next part from main when the old tree or branch still stands on the landed part, pushes it without force and opens no empty PR.
4. A merged worker PR that holds only plan or research files, or whose files cannot be read, ticks no part.
Not in this change: the worker does not yet cut a change that is already built too big.

## Work order

Outcome: A ticket too big for one PR gets its part lines from the drafter, and the worker starts each next part from main. 1. linear-dor-drafter.py writes the part lines when the change does not fit one PR, refuses a Parts bullet without a part line, and a redraft never loses a landed part. 2. A ticket that cannot be cut stops after the drafter's 3 tries with the cause and the next actor, agent sana, on the ticket. 3. linear-worker.sh starts the next part from main when the old tree or branch still stands on the landed part, pushes it without force and opens no empty PR. 4. A merged worker PR that holds only plan or research files, or whose files cannot be read, ticks no part. Not in this change: the worker does not yet cut a change that is already built too big.
Readers: linear-worker.sh reads the parts through exec_ticket_gate.part_note and puts them in the build prompt and the second runner's prompt, linear-not-done-reopen.py and linear-sync.py done read them through exec_ticket_gate.land_part
Writers: linear-dor-drafter.py writes the part lines; linear-not-done-reopen.py and linear-sync.py done tick them
Callers: com.kipi.linear-dor runs the drafter, com.kipi.linear-not-done-reopen the reopen every hour, kipi-dispatch.sh and converge.sh the worker
Copies: none found
Deliberate break: The worker no longer calls start_next_part; the worker suite has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Part 2 of 3: the drafter writes the parts and the worker starts the next one from main
