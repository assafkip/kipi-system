---
id: ASK-3829-r8b-one-charge
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/attempts-ledger.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-attempts-ledger.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-attempts-ledger.py
required_reviews: []
work_order: stated
new_files: []
run_step: "on the jobs' copy, two charges with one run name on a throwaway ledger file read count 1"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T08:32:02Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

One worker run charges a ticket at most one attempt, and bump_attempt holds that itself: linear-worker.sh names its run to attempts-ledger.py, which leaves the count alone when the row already carries that run and keeps the newest reason. The next run charges again; a caller that names no run is counted as before.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One worker run charges a ticket at most one attempt, and bump_attempt holds that itself: linear-worker.sh names its run to attempts-ledger.py, which leaves the count alone when the row already carries that run and keeps the newest reason. The next run charges again; a caller that names no run is counted as before.
Readers: linear-worker.sh and converge.sh read count and why; cap-ladder.py reads count
Writers: attempts-ledger.py, the one writer of the attempts file
Callers: linear-worker.sh bump_attempt; converge.sh calls bump-attempt without a run
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the ledger ignores the run it is given; the one-charge case has to go red.
Live check: on the jobs' copy, two charges with one run name on a throwaway ledger file read count 1

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
