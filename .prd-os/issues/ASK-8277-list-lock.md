---
id: ASK-8277-list-lock
title: Work has an end: every ticket and project says when it is finished, and then closes
status: closed
priority: p1
parent_prd: linear:ASK-8277
allowed_files:
  - q-system/.q-system/scripts/exec_ticket_gate.py
  - q-system/.q-system/scripts/linear_connector.py
  - q-system/.q-system/tests/test_linear_connector.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_linear_connector.py
required_reviews: []
work_order: stated
run_step: "an added line on a real ticket through the connector is refused, and the replay of the open board refuses no ready ticket"
---
<!-- generated-by: prd_split.py prd=linear:ASK-8277 finding=linear-dor at=2026-12-30T21:18:03Z -->

# Work has an end: every ticket and project says when it is finished, and then closes

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8277`

## Acceptance

A finish list cannot be changed by an agent. exec_ticket_gate.py reads the list of a ticket: its own section, or Done when and the boxes of an older ticket. Through the Linear connector a line is added, reworded or struck only with the founder's words of that day, looked up in his own typed messages of the transcript; a tick needs what was seen. The same lock on a project is the next pull request. Searched first: finish line, done when, unchecked, close guard; then completed, scope, acceptance. Found unchecked_items, ticket_parts, done_refusal and done_guard in exec_ticket_gate.py and extended them. Missing was any judgment of a text edit.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A finish list cannot be changed by an agent. exec_ticket_gate.py reads the list of a ticket: its own section, or Done when and the boxes of an older ticket. Through the Linear connector a line is added, reworded or struck only with the founder's words of that day, looked up in his own typed messages of the transcript; a tick needs what was seen. The same lock on a project is the next pull request. Searched first: finish line, done when, unchecked, close guard; then completed, scope, acceptance. Found unchecked_items, ticket_parts, done_refusal and done_guard in exec_ticket_gate.py and extended them. Missing was any judgment of a text edit.
Readers: the PreToolUse hook on every Linear connector tool; linear-not-done-reopen.py and prd_split.py load the same module
Writers: none; the gate writes only its own log
Callers: the hook line in .claude/settings.json and settings-template.json, wired today
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; the hook runs that copy
Deliberate break: the founder's words are accepted without looking at who typed them; the test for his own words has to go red
Live check: an added line on a real ticket through the connector is refused, and the replay of the open board refuses no ready ticket

## Deliverables

<!-- Check each box when it ships. -->
- [x] Work has an end: every ticket and project says when it is finished, and then closes

## Amendments

### 2026-12-30T21:29:11Z
Reason: The project half moves to the next pull request: both halves were about 370 lines, over the limit of 300

Before:
- allowed_files: ['q-system/.q-system/scripts/exec_ticket_gate.py', 'q-system/.q-system/scripts/linear_connector.py', 'q-system/.q-system/tests/test_linear_connector.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_linear_connector.py']
- disallowed_files: []
- run_step: an added line on a real ticket through the connector is refused, and the replay of the open board refuses no ready ticket

After:
- allowed_files: ['q-system/.q-system/scripts/exec_ticket_gate.py', 'q-system/.q-system/scripts/linear_connector.py', 'q-system/.q-system/tests/test_linear_connector.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_linear_connector.py']
- disallowed_files: []
- run_step: an added line on a real ticket through the connector is refused, and the replay of the open board refuses no ready ticket
