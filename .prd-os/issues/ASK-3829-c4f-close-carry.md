---
id: ASK-3829-c4f-close-carry
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/same_fault.py
  - plugins/kipi-dsse/scripts/test_same_fault.py
  - q-system/.q-system/scripts/order-close-delta.py
  - q-system/.q-system/tests/test_order_close_delta.py
  - q-system/.q-system/tests/fixtures/order_close_pr1858.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_same_fault.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_order_close_delta.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/fixtures/order_close_pr1858.json
run_step: "approval_carry_paths on main answers carry for PR 1858 from its approved commit to its head, without a model call"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T06:34:27Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An order whose accepted finding also matches the order's own text closes at the approved commit, and an approval survives a close whose receipt names a later commit that only ticked boxes. 1. same_fault.hits() leaves out the order's own file and its own closing records, by exact name, so no other order's file is left out. 2. order-close-delta.py takes a receipt for a later commit only when everything between the approved commit and that commit is ticked boxes in that one order's own file, and the commit is between the approved one and the head. The final delta keeps every rule it has. A code line, another order, a changed scope, check, path or finding text, a deleted or renamed file, and a commit that does not come after the approved one are refused.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An order whose accepted finding also matches the order's own text closes at the approved commit, and an approval survives a close whose receipt names a later commit that only ticked boxes. 1. same_fault.hits() leaves out the order's own file and its own closing records, by exact name, so no other order's file is left out. 2. order-close-delta.py takes a receipt for a later commit only when everything between the approved commit and that commit is ticked boxes in that one order's own file, and the commit is between the approved one and the head. The final delta keeps every rule it has. A code line, another order, a changed scope, check, path or finding text, a deleted or renamed file, and a commit that does not come after the approved one are refused.
Readers: issue_findings.py set-disposition and issue_runner.py close through same_fault, approval_carry_paths in pr-verdict-lib.sh through order-close-delta.py
Writers: issue_runner.py close writes the receipt; neither script here writes
Callers: prd_road.py seal, pr-review-agent.sh, review-risk-lib.sh
Copies: the pinned job checkout of kipi-system, moved by its own job, the kipi-dsse plugin copy of each instance, written by the fleet updater
Deliberate break: order-close-delta.py takes any later commit that a receipt names; the case with a code line before the tick commit has to go red.
Live check: approval_carry_paths on main answers carry for PR 1858 from its approved commit to its head, without a model call

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
