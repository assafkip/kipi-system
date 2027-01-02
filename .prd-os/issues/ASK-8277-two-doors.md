---
id: ASK-8277-two-doors
title: Work has an end: every ticket and project says when it is finished, and then closes
status: closed
priority: p1
parent_prd: linear:ASK-8277
allowed_files:
  - plugins/prd-os/.claude-plugin/plugin.json
  - plugins/prd-os/scripts/prd_split.py
  - plugins/prd-os/tests/test_prd_split_from_linear.py
  - q-system/.q-system/scripts/exec_ticket_gate.py
  - q-system/.q-system/scripts/linear_connector.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/test-worker-step0.sh
  - q-system/.q-system/tests/test_linear_connector.py
  - q-system/.q-system/terminal-states.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_linear_connector.py plugins/prd-os/tests/test_prd_split_from_linear.py
  - bash q-system/.q-system/scripts/test/test-worker-step0.sh
required_reviews: []
work_order: stated
run_step: "the worker's dry run on the real board picks ready tickets and names the ones without a list; a second order for a served line of a real ticket is refused"
serves: "Every ticket and every project carries one \"The work is finished when\" list. A builder cannot start without it and cannot open a PR that serves none of its lines."
---
<!-- generated-by: prd_split.py prd=linear:ASK-8277 finding=linear-dor at=2026-12-30T21:43:04Z -->

# Work has an end: every ticket and project says when it is finished, and then closes

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8277`

## Acceptance

No build starts on a ticket that does not say when its work is finished, and no order opens without the open line it serves. prd_split.py writes `serves` into the order; a second order for the same line says in `still_open` what is not true yet and the run that showed it. The worker hands a ticket without a list to the drafter. A reviewer's finding that breaks no line and nothing on main is a minor. A project has the same lock through the connector, completes only when every line is proven, and then takes no ticket. Searched first: serves, finish line, done when, closeout scope; then drafter, needs-scope, part_note. Found finish_list and ticket_parts in exec_ticket_gate.py, hand_to_drafter in linear-worker.sh and _ticket_parts in prd_split.py, and extended them. Missing was any question about which line a change serves.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: No build starts on a ticket that does not say when its work is finished, and no order opens without the open line it serves. prd_split.py writes `serves` into the order; a second order for the same line says in `still_open` what is not true yet and the run that showed it. The worker hands a ticket without a list to the drafter. A reviewer's finding that breaks no line and nothing on main is a minor. A project has the same lock through the connector, completes only when every line is proven, and then takes no ticket. Searched first: serves, finish line, done when, closeout scope; then drafter, needs-scope, part_note. Found finish_list and ticket_parts in exec_ticket_gate.py, hand_to_drafter in linear-worker.sh and _ticket_parts in prd_split.py, and extended them. Missing was any question about which line a change serves.
Readers: prd_road.py open runs prd_split.py for every order; linear-worker.sh reads the picked rows; the PreToolUse hook on the Linear connector; the reviewer reads the prompt
Writers: prd_split.py writes the order file; the worker labels through hand_to_drafter
Callers: prd_road.py open; the dispatch job runs linear-worker.sh; .claude/settings.json runs the hook; review-redrive and sessions run pr-review-agent.sh
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; the installed prd-os plugin
Deliberate break: a second order for a line opens without saying what is still not true; its test has to go red
Live check: the worker's dry run on the real board picks ready tickets and names the ones without a list; a second order for a served line of a real ticket is refused

## Deliverables

<!-- Check each box when it ships. -->
- [x] Work has an end: every ticket and project says when it is finished, and then closes

## Amendments

### 2026-12-30T22:49:41Z
Reason: the worker's new exit is registered in terminal-states.json (CI)

Before:
- allowed_files: ['plugins/prd-os/.claude-plugin/plugin.json', 'plugins/prd-os/scripts/prd_split.py', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'q-system/.q-system/scripts/exec_ticket_gate.py', 'q-system/.q-system/scripts/linear_connector.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-worker-step0.sh', 'q-system/.q-system/tests/test_linear_connector.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_linear_connector.py plugins/prd-os/tests/test_prd_split_from_linear.py', 'bash q-system/.q-system/scripts/test/test-worker-step0.sh']
- disallowed_files: []
- run_step: the worker's dry run on the real board picks ready tickets and names the ones without a list; a second order for a served line of a real ticket is refused

After:
- allowed_files: ['plugins/prd-os/.claude-plugin/plugin.json', 'plugins/prd-os/scripts/prd_split.py', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'q-system/.q-system/scripts/exec_ticket_gate.py', 'q-system/.q-system/scripts/linear_connector.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-worker-step0.sh', 'q-system/.q-system/tests/test_linear_connector.py', 'q-system/.q-system/terminal-states.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_linear_connector.py plugins/prd-os/tests/test_prd_split_from_linear.py', 'bash q-system/.q-system/scripts/test/test-worker-step0.sh']
- disallowed_files: []
- run_step: the worker's dry run on the real board picks ready tickets and names the ones without a list; a second order for a served line of a real ticket is refused
