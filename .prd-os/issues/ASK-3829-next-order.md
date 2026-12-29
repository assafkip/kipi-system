---
id: ASK-3829-next-order
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/tests/test_worker_closes_order.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py
required_reviews: []
work_order: stated
run_step: "the cases closed_then_clash, old_refused and moved_clash and proof.sh rerun on main"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T18:49:16Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A change that needs a repair after its order was closed gets its next order and goes on: linear-worker.sh road_open follows the next_order that prd_road.py names, a second and a third time too. An order that is already open on the branch is continued, whoever opened it, so a PR never gets a second open order. Verify, answers, close and arm work on that same order.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A change that needs a repair after its order was closed gets its next order and goes on: linear-worker.sh road_open follows the next_order that prd_road.py names, a second and a third time too. An order that is already open on the branch is continued, whoever opened it, so a PR never gets a second open order. Verify, answers, close and arm work on that same order.
Readers: linear-worker.sh road_open reads the branch through road_open_order and the next_order of prd_road.py open; everything after it reads ROAD_ORDER and ROAD_BOX
Writers: prd_road.py open writes the order, road_commit_order commits it, road_close closes it; pr-owner.py opens orders on PRs without a worker
Callers: linear-worker.sh, started by kipi-dispatch.sh and converge.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the worker without the change: the repair asks for the closed order and no build starts
Live check: the cases closed_then_clash, old_refused and moved_clash and proof.sh rerun on main

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
