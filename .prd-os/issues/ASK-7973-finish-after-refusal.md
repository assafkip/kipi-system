---
id: ASK-7973-finish-after-refusal
title: The finish step starts although an older refusal set the ticket aside
status: closed
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - kipi-dispatch.sh
  - q-system/.q-system/scripts/cap_states.py
  - q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh
  - q-system/.q-system/hold-label-consumers.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh
  - python3 -m pytest -v q-system/.q-system/tests/test_cap_states.py
  - bash q-system/.q-system/scripts/test/test-terminal-states.sh
required_reviews: []
work_order: stated
run_step: "python3 q-system/.q-system/scripts/cap_states.py finish-times | grep -c ASK-"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-25T04:21:59Z -->

# The finish step starts although an older refusal set the ticket aside

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

A ticket whose old branch refusal is followed by the ladder's finish step is offered to the worker again, so the finish run can start on the PR's own branch. A refusal after the finish holds as before.

## Work order

Outcome: A ticket whose old branch refusal is followed by the ladder's finish step is offered to the worker again, so the finish run can start on the PR's own branch. A refusal after the finish holds as before.
Readers: cap_states.py finish-times reads the ladder state file; branch_refused_active asks it once per call
Writers: branch_refused_active prunes dispatch-branch-refused.tsv through a temp file and a rename, as before
Callers: kipi-dispatch.sh, once per tick (launchd job com.kipi.dispatch)
Copies: none found
Deliberate break: the comparison finish > refusal is never true: ASK-7 stays set aside and case U5o goes red
Live check: python3 q-system/.q-system/scripts/cap_states.py finish-times | grep -c ASK-

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The finish step starts although an older refusal set the ticket aside

## Amendments

### 2026-12-25T04:23:58Z
Reason: test_cap_states.py is a pytest file; run directly it prints no case

Before:
- allowed_files: ['kipi-dispatch.sh', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['bash q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'python3 q-system/.q-system/tests/test_cap_states.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/cap_states.py finish-times | grep -c ASK-

After:
- allowed_files: ['kipi-dispatch.sh', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['bash q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'python3 -m pytest -v q-system/.q-system/tests/test_cap_states.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/cap_states.py finish-times | grep -c ASK-

### 2026-12-25T04:54:03Z
Reason: the terminal-state check counts exits in the dispatcher and was red on GitHub

Before:
- allowed_files: ['kipi-dispatch.sh', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['bash q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'python3 -m pytest -v q-system/.q-system/tests/test_cap_states.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/cap_states.py finish-times | grep -c ASK-

After:
- allowed_files: ['kipi-dispatch.sh', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['bash q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'python3 -m pytest -v q-system/.q-system/tests/test_cap_states.py', 'bash q-system/.q-system/scripts/test/test-terminal-states.sh']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/cap_states.py finish-times | grep -c ASK-
