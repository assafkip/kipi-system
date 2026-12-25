---
id: ASK-4947-close-records
title: "An approval stays over a close that holds the order's findings"
status: closed
priority: p1
parent_prd: linear:ASK-4947
allowed_files:
  - q-system/.q-system/scripts/order-close-delta.py
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/tests/test_order_close_delta.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 q-system/.q-system/scripts/order-close-delta.py \"$HOME/projects/chief\" 40702b5e8 264ade4c1 | grep 'order-close ASK-7244'"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4947 finding=linear-dor at=2026-12-24T23:12:59Z -->

# An approval stays over a close that holds the order's findings

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4947`

## Acceptance

An approval stays when the push after it holds the close of one work order with that order's findings file. 1. The file is the closed order's own, new or with rows only added at its end, each row a finding of that order. 2. A changed, moved or removed row, another order's file, or a line that is no finding is read again.

## Work order

Outcome: An approval stays when the push after it holds the close of one work order with that order's findings file. 1. The file is the closed order's own, new or with rows only added at its end, each row a finding of that order. 2. A changed, moved or removed row, another order's file, or a line that is no finding is read again.
Readers: approval_carry_paths in pr-verdict-lib.sh, which the reviewer, the ladder and the merge ask
Writers: issue_runner.py import-review and issue_findings.py write the findings file; order-close-delta.py writes nothing
Callers: _approval_carry_step in pr-verdict-lib.sh
Copies: receipt-carry-approval.sh holds the receipt-only rule and stays
Deliberate break: Each of these must turn test_order_close_delta.py red: a row the writer would refuse is taken; a push is no longer looked at commit by commit; a changed old row is taken; an added row of another order is taken; a deleted findings file is taken.
Live check: python3 q-system/.q-system/scripts/order-close-delta.py "$HOME/projects/chief" 40702b5e8 264ade4c1 | grep 'order-close ASK-7244'

## Deliverables

<!-- Check each box when it ships. -->
- [x] An approval stays over a close that holds the order's findings

## Amendments

### 2026-12-24T23:19:11Z
Reason: Two orders closed one after the other (PR 1702) cost a read too: the push is looked at commit by commit

Before:
- allowed_files: ['q-system/.q-system/scripts/order-close-delta.py', 'q-system/.q-system/tests/test_order_close_delta.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/order-close-delta.py "$HOME/projects/chief" 40702b5e8 264ade4c1 | grep 'order-close ASK-7244'

After:
- allowed_files: ['q-system/.q-system/scripts/order-close-delta.py', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_order_close_delta.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/order-close-delta.py "$HOME/projects/chief" 40702b5e8 264ade4c1 | grep 'order-close ASK-7244'

### 2026-12-24T23:44:37Z
Reason: First read: a row must be one the findings writer itself would take

Before:
- allowed_files: ['q-system/.q-system/scripts/order-close-delta.py', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_order_close_delta.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/order-close-delta.py "$HOME/projects/chief" 40702b5e8 264ade4c1 | grep 'order-close ASK-7244'

After:
- allowed_files: ['q-system/.q-system/scripts/order-close-delta.py', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_order_close_delta.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/order-close-delta.py "$HOME/projects/chief" 40702b5e8 264ade4c1 | grep 'order-close ASK-7244'
