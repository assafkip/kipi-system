---
id: ASK-3829-tiny-followup
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py
required_reviews: []
work_order: stated
new_files: []
run_step: "from the jobs' copy, the first call of tiny on a real small change prints the review command before its long work"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T03:27:18Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

tiny asks for a review only when the close can work. 1. A repair that touches a file outside the order is refused before a review is asked for. 2. The fallback of a change that is not tiny names a command that works in a new tree, and says that the order has to be committed before the review. 3. Before the long work tiny says that a light approval does not close it, with the exact review command; a light approval at the second call is refused at once, without a new verify, and the committed order stays.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: tiny asks for a review only when the close can work. 1. A repair that touches a file outside the order is refused before a review is asked for. 2. The fallback of a change that is not tiny names a command that works in a new tree, and says that the order has to be committed before the review. 3. Before the long work tiny says that a light approval does not close it, with the exact review command; a light approval at the second call is refused at once, without a new verify, and the committed order stays.
Readers: hand lanes read `next`, `why` and the first printed line
Writers: prd_road.py tiny
Callers: hand lanes only
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: tiny looks only at the allowed files for a repair; the case of the file outside the order has to go red.
Live check: from the jobs' copy, the first call of tiny on a real small change prints the review command before its long work

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
