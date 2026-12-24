---
id: ASK-7444-converge-unread
title: converge.sh does not take a PR list it could not read for no PR
status: in-progress
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/terminal-states.json
  - q-system/.q-system/tests/test_converge_unread_pr.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_converge_unread_pr.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_converge_unread_pr.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_converge_unread_pr.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_converge_unread_pr.py.json
run_step: "bash q-system/.q-system/scripts/converge.sh --issue ASK-7444 --dry"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T06:30:59Z -->

# converge.sh does not take a PR list it could not read for no PR

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

## Acceptance

When GitHub refuses the PR list, converge.sh stops with exit 9, charges no attempt and pages nobody; an empty list is still no PR.

## Work order

Outcome: When GitHub refuses the PR list, converge.sh stops with exit 9, charges no attempt and pages nobody; an empty list is still no PR.
Readers: the dispatcher and the worker read converge.sh's exit; 9 is already the code for a condition of the machine
Writers: converge.sh charges the attempt in the ledger, and does not on this path
Callers: kipi-dispatch.sh starts converge.sh for one ticket
Copies: the pinned dispatch checkout carries this file at main
Deliberate break: on main a refused list gives exit 7, one attempt charged and a page
Live check: bash q-system/.q-system/scripts/converge.sh --issue ASK-7444 --dry

## Deliverables

<!-- Check each box when it ships. -->
- [ ] converge.sh does not take a PR list it could not read for no PR
