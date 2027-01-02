---
id: ASK-8277-closes-itself
title: Work has an end: every ticket and project says when it is finished, and then closes
status: closed
priority: p1
parent_prd: linear:ASK-8277
allowed_files:
  - q-system/.q-system/scripts/alert-to-linear.py
  - q-system/.q-system/scripts/exec_ticket_gate.py
  - q-system/.q-system/scripts/fleet-health-daily.py
  - q-system/.q-system/scripts/linear-alert-triage.py
  - q-system/.q-system/scripts/linear-not-done-reopen.py
  - q-system/.q-system/scripts/linear-sync.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/spillover-linear-check.py
  - q-system/.q-system/tests/test_exec_ticket_gate.py
  - q-system/.q-system/tests/test_linear_connector.py
  - q-system/.q-system/tests/test_linear_not_done_reopen.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_exec_ticket_gate.py q-system/.q-system/tests/test_linear_not_done_reopen.py q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_done_refuses_lessons.py
required_reviews: []
work_order: stated
run_step: "the hourly job's report on the real board: ASK-3829 with a PR open stays, a ticket in In Review with a receipt goes to Done, no other ticket moves"
serves: "When every line has its proof, the ticket closes and the project is set to Completed by itself. After that nothing is added to it."
---
<!-- generated-by: prd_split.py prd=linear:ASK-8277 finding=linear-dor at=2026-12-30T22:33:58Z -->

# Work has an end: every ticket and project says when it is finished, and then closes

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8277`

## Acceptance

A merge closes no ticket by itself. close_refusal in exec_ticket_gate.py says what proof is missing: a line of the own list without Seen, an open or draft PR, no merge and no run, or a merge that carried an order without its close receipt. The hourly linear-not-done-reopen.py moves a ticket from In Review to Done with its proof, or back to Backlog once per merge, and completes a project whose every line is proven. A run that finds the work done proves the lines it names with `Line N: <what it saw>`. done_state is the one place that hands out Done, and the five scripts that picked it by themselves ask it. Searched first: merge close, completed state, reopen; then receipt, unchecked box, In Review. Found linear-not-done-reopen.py, plan_merge_close, done_guard and cmd_done, and extended them. Missing was any question about the proof, and any way for a project to complete.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A merge closes no ticket by itself. close_refusal in exec_ticket_gate.py says what proof is missing: a line of the own list without Seen, an open or draft PR, no merge and no run, or a merge that carried an order without its close receipt. The hourly linear-not-done-reopen.py moves a ticket from In Review to Done with its proof, or back to Backlog once per merge, and completes a project whose every line is proven. A run that finds the work done proves the lines it names with `Line N: <what it saw>`. done_state is the one place that hands out Done, and the five scripts that picked it by themselves ask it. Searched first: merge close, completed state, reopen; then receipt, unchecked box, In Review. Found linear-not-done-reopen.py, plan_merge_close, done_guard and cmd_done, and extended them. Missing was any question about the proof, and any way for a project to complete.
Readers: the PreToolUse hook on the Linear connector; the worker posts .sana-already-done through linear-sync.py done; Linear shows the state
Writers: linear-not-done-reopen.py moves tickets and completes projects; linear-sync.py, alert-to-linear.py, fleet-health-daily.py, linear-alert-triage.py and spillover-linear-check.py set Done through done_state
Callers: com.kipi.linear-not-done-reopen runs hourly with --apply; the dispatch job runs linear-worker.sh; .claude/settings.json runs the hook
Copies: the job's own copy under ~/.local/state/kipi/jobs/com.kipi.linear-not-done-reopen and the dispatch copy, each moved by its own job
Deliberate break: a merge with an order and without its receipt closes the ticket; its test has to go red
Live check: the hourly job's report on the real board: ASK-3829 with a PR open stays, a ticket in In Review with a receipt goes to Done, no other ticket moves

## Deliverables

<!-- Check each box when it ships. -->
- [x] Work has an end: every ticket and project says when it is finished, and then closes

## Amendments

### 2026-12-30T23:06:54Z
Reason: the review of part 2 found that a closed ticket of a finished project could open again; its test is in test_linear_connector.py

Before:
- allowed_files: ['q-system/.q-system/scripts/alert-to-linear.py', 'q-system/.q-system/scripts/exec_ticket_gate.py', 'q-system/.q-system/scripts/fleet-health-daily.py', 'q-system/.q-system/scripts/linear-alert-triage.py', 'q-system/.q-system/scripts/linear-not-done-reopen.py', 'q-system/.q-system/scripts/linear-sync.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/spillover-linear-check.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_linear_not_done_reopen.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_exec_ticket_gate.py q-system/.q-system/tests/test_linear_not_done_reopen.py q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_done_refuses_lessons.py']
- disallowed_files: []
- run_step: the hourly job's report on the real board: ASK-3829 with a PR open stays, a ticket in In Review with a receipt goes to Done, no other ticket moves

After:
- allowed_files: ['q-system/.q-system/scripts/alert-to-linear.py', 'q-system/.q-system/scripts/exec_ticket_gate.py', 'q-system/.q-system/scripts/fleet-health-daily.py', 'q-system/.q-system/scripts/linear-alert-triage.py', 'q-system/.q-system/scripts/linear-not-done-reopen.py', 'q-system/.q-system/scripts/linear-sync.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/spillover-linear-check.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_linear_connector.py', 'q-system/.q-system/tests/test_linear_not_done_reopen.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_exec_ticket_gate.py q-system/.q-system/tests/test_linear_not_done_reopen.py q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_done_refuses_lessons.py']
- disallowed_files: []
- run_step: the hourly job's report on the real board: ASK-3829 with a PR open stays, a ticket in In Review with a receipt goes to Done, no other ticket moves
