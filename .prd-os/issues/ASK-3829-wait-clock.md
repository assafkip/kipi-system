---
id: ASK-3829-wait-clock
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/tests/test_hold_label_consumers.py
disallowed_files: []
required_checks:
  - python3 -m pytest q-system/.q-system/tests/test_hold_label_consumers.py -q -k clock
required_reviews: []
work_order: stated
run_step: "the tests of PR 1967 are green on GitHub"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "PR 1967 is red in one shard: a deadline without a row."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T02:17:37Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The list of clocks names the seconds that pr-progress-watch-guard.py reads out of a command, so the check on every wait is green again. Proven by the test test_hold_label_consumers.py. Step S7, the second order of PR 1967.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The list of clocks names the seconds that pr-progress-watch-guard.py reads out of a command, so the check on every wait is green again. Proven by the test test_hold_label_consumers.py. Step S7, the second order of PR 1967.
Readers: searched clocks, deadline, holds; the list is read by test_hold_label_consumers.py only
Writers: none: one row of data
Callers: the test in CI
Copies: none
Deliberate break: the row in hold-label-consumers.json, proven by test_hold_label_consumers.py, is taken out: the check is red
Live check: the tests of PR 1967 are green on GitHub

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T02:25:29Z
Reason: the order's own check file belongs to its files: seal wants a check that runs one of them

Before:
- allowed_files: ['q-system/.q-system/hold-label-consumers.json']
- required_checks: ['python3 -m pytest q-system/.q-system/tests/test_hold_label_consumers.py -q -k clock']
- disallowed_files: []
- run_step: the tests of PR 1967 are green on GitHub

After:
- allowed_files: ['q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/tests/test_hold_label_consumers.py']
- required_checks: ['python3 -m pytest q-system/.q-system/tests/test_hold_label_consumers.py -q -k clock']
- disallowed_files: []
- run_step: the tests of PR 1967 are green on GitHub
