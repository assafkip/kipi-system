---
id: ASK-3829-r4e-writer
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/scripts/no-pr-reason-lib.sh
  - q-system/.q-system/scripts/test/test-converge.sh
  - q-system/.q-system/scripts/test/test-no-pr-reason.sh
  - q-system/.q-system/scripts/test/test-worker-road.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-road.sh
  - bash q-system/.q-system/scripts/test/test-converge.sh
  - bash q-system/.q-system/scripts/test/test-no-pr-reason.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "from the jobs' copy, converge on an approved kipi-system PR says that the order's close writes the receipt"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-28T22:59:31Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

One writer of a ticket's receipt. converge.sh writes its own only for a repository where the road is off; on the road the order's close writes it. The road mode is read from one function in pr-verdict-lib.sh by the worker and converge. A refused order check has its own reason, order-refused, in no-pr-reason-lib.sh and in the run result, and the third refusal starts linear-dor-drafter.py, because cap-ladder.py is switched off.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One writer of a ticket's receipt. converge.sh writes its own only for a repository where the road is off; on the road the order's close writes it. The road mode is read from one function in pr-verdict-lib.sh by the worker and converge. A refused order check has its own reason, order-refused, in no-pr-reason-lib.sh and in the run result, and the third refusal starts linear-dor-drafter.py, because cap-ladder.py is switched off.
Readers: converge.sh's stop page, stall-check.py through the run result, linear-dor-drafter.py
Writers: issue_runner.py close on the road; converge.sh where the road is off
Callers: kipi-dispatch.sh runs converge.sh, which runs linear-worker.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: converge writes its receipt in every mode, as on main today; test-converge.sh has to go red.
Live check: from the jobs' copy, converge on an approved kipi-system PR says that the order's close writes the receipt

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
