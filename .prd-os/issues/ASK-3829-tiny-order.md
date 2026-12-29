---
id: ASK-3829-tiny-order
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/check_budget.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py
required_reviews: []
work_order: stated
new_files: []
run_step: "from the jobs' copy, one real tiny change of kipi-system goes through both calls of tiny, and kipi/road-report on GitHub says GREEN"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T02:50:18Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A very small change that goes through prd_road.py tiny gets a green answer from the road judge. 1. Called before the review, tiny opens and verifies the order, commits it and answers exit 2 with the next step: push, then the review command. The same call after the approval seals. 2. A second call at any point makes no second order and no second receipt, a repair is verified again, and a change that grew too big for tiny is refused with the way to a normal order. 3. An order written before the review is accepted by spec-merge-gate.py --road, one written after it is not. 4. Exit codes stay, and the last output line stays one JSON object.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A very small change that goes through prd_road.py tiny gets a green answer from the road judge. 1. Called before the review, tiny opens and verifies the order, commits it and answers exit 2 with the next step: push, then the review command. The same call after the approval seals. 2. A second call at any point makes no second order and no second receipt, a repair is verified again, and a change that grew too big for tiny is refused with the way to a normal order. 3. An order written before the review is accepted by spec-merge-gate.py --road, one written after it is not. 4. Exit codes stay, and the last output line stays one JSON object.
Readers: hand lanes read the exit code and `next` of the last output line, spec-merge-gate.py --road reads the committed order at the reviewed commit
Writers: prd_road.py tiny commits the order file, and seal commits its records
Callers: hand lanes only; the fleet worker calls open, verify and seal and does not call tiny
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: tiny seals without a commit of the order first; the case that commits the order before the review has to go red.
Live check: from the jobs' copy, one real tiny change of kipi-system goes through both calls of tiny, and kipi/road-report on GitHub says GREEN

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
