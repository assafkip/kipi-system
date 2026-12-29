---
id: ASK-3829-r4k-close-minors
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/tests/test_carried_head.py
  - q-system/.q-system/tests/test_approval_carry_writer.py
  - q-system/.q-system/tests/test_worker_closes_order.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_approval_carry_writer.py q-system/.q-system/tests/test_carried_head.py
required_reviews: []
work_order: stated
run_step: "proof.sh runs four made-up tickets on main in the mode on after the merge"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T14:22:13Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A closed order of any length reads as closed in the worker. A converge run without a tree finds the receipt on the read commit or on a head the approval was carried to, and pages nothing in a repo that keeps no receipts; a receipt that is missing is still named.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A closed order of any length reads as closed in the worker. A converge run without a tree finds the receipt on the read commit or on a head the approval was carried to, and pages nothing in a repo that keeps no receipts; a receipt that is missing is still named.
Readers: road_close and road_seal_push in linear-worker.sh; receipt_ensure in converge.sh
Writers: none new
Callers: converge.sh, started by kipi-dispatch.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the two scripts as they were on main at 1909: three cases go red, one per finding
Live check: proof.sh runs four made-up tickets on main in the mode on after the merge

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
