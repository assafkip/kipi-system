---
id: ASK-7974-first-start
title: A ticket is over 72 hours from its first start, and it goes first
status: in-progress
priority: p1
parent_prd: linear:ASK-7974
allowed_files:
  - q-system/.q-system/scripts/stall-sweep.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/tests/test_stall_sweep_stuck_prs.py
  - q-system/.q-system/tests/test_stall_sweep_overdue.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_stall_sweep_overdue.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_stall_sweep_overdue.py q-system/.q-system/tests/test_stall_sweep_stuck_prs.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_stall_sweep_overdue.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_stall_sweep_overdue.py.json
run_step: "python3 q-system/.q-system/scripts/stall-sweep.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7974 finding=linear-dor at=2026-12-24T22:50:00Z -->

# A ticket is over 72 hours from its first start, and it goes first

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7974`

## Acceptance

The age of a ticket counts from its first start, so a ticket that loops grows old. Every hourly run names one next script for each ticket over 72 hours. The worker picks such a ticket after the critical ones and before a fresh one. Nothing closes by age.

## Work order

Outcome: The age of a ticket counts from its first start. Every hourly run names one next script for each ticket over 72 hours, and the worker picks such a ticket after the critical ones and before a fresh one.
Readers: pick_order_key in linear-worker.sh reads stall-overdue.json; people read the OVER 72H lines and last-run.json
Writers: stall-sweep.py under --apply is the one writer of first-starts.json and stall-overdue.json
Callers: com.kipi.stall-sweep hourly; every worker pick
Copies: the sweep's own pinned checkout and the dispatch checkout both follow main
Deliberate break: without the change test_stall_sweep_overdue.py fails; with the first start replaced by the last, the loop case fails; with the overdue place taken out of pick_order_key, the pick order case fails
Live check: after the merge, the next hourly run writes stall-overdue.json, and the pick order of the next dry worker run puts an overdue ticket before a fresh one

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A ticket is over 72 hours from its first start, and it goes first
