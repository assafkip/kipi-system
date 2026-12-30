---
id: ASK-3829-refusal-kept
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/no-pr-reason-lib.sh
  - q-system/.q-system/tests/test_worker_push_refused.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_push_refused.py
required_reviews: []
work_order: stated
run_step: "after the merge, the rehearsal case of a builder that never repairs on a copy with the real hooks: the ladder ends it with fewer than 36 builds"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T15:27:53Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The first build of the next run gets the words of the hook that refuses the commit waiting in the tree: the worker asks the hooks with its own dry run before the build. The words are gone when the push went through. When the same check refuses again after a builder was told, the run buys no second build. Builder: Kimi through fleet-run.sh, then Ergo.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The first build of the next run gets the words of the hook that refuses the commit waiting in the tree: the worker asks the hooks with its own dry run before the build. The words are gone when the push went through. When the same check refuses again after a builder was told, the run buys no second build. Builder: Kimi through fleet-run.sh, then Ergo.
Readers: searched refusals/, ROAD_REFUSED, refusal_rework_note and REWORK=, then last refusal, last reason and push refused; found the refusals file that converge.sh deletes before each round and base_red.py reads as a commit refusal, ROAD_REFUSED as the slot of a first prompt that also changes gates and charges, and push_branch --dry-run which asks the hooks after the build only; missing: nobody asks them before the first build
Writers: none new: the hooks are asked again, no text is stored
Callers: converge.sh, started by kipi-dispatch.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the hooks are not asked before the first build: that build repeats the refused change and the run needs one more
Live check: after the merge, the rehearsal case of a builder that never repairs on a copy with the real hooks: the ladder ends it with fewer than 36 builds

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
