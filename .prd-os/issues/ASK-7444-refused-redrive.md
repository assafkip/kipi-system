---
id: ASK-7444-refused-redrive
title: A redrive refused in this tick is not picked again in it
status: in-progress
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - kipi-dispatch.sh
  - q-system/.q-system/scripts/ci-redrive.py
  - q-system/.q-system/scripts/review-redrive.py
  - q-system/.q-system/scripts/test/test-ci-redrive.sh
  - q-system/.q-system/tests/test_redrive_leaves_out_refused.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_redrive_leaves_out_refused.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_redrive_leaves_out_refused.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_redrive_leaves_out_refused.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_redrive_leaves_out_refused.py.json
run_step: "bash -c 'export KIPI_ATTEMPTS=\"$(mktemp -d)/attempts.json\" KIPI_NOTIFY=true; export KIPI_PICK_EXCLUDE=\"$(python3 q-system/.q-system/scripts/review-redrive.py --repo-dir . select --all | cut -f2 | xargs)\"; python3 q-system/.q-system/scripts/review-redrive.py --repo-dir . select 2>&1 | grep \"is left out of this pass\"'"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T09:56:36Z -->

# A redrive refused in this tick is not picked again in it

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

## Acceptance

A redrive that the parallel gate refused is not picked again in the same tick: both redrives offer the next one or let the fresh pick stand, and the refused one stays owed with its attempt unspent.

## Work order

Outcome: A redrive that the parallel gate refused is not picked again in the same tick: both redrives offer the next one or let the fresh pick stand, and the refused one stays owed with its attempt unspent.
Readers: offerable() in ci-redrive.py reads KIPI_PICK_EXCLUDE for both redrives; the worker already reads the same name for the fresh pick
Writers: kipi-dispatch.sh builds the list with capacity_pick_exclude from this tick's refused, started and live tickets
Callers: kipi-dispatch.sh is the only caller of redrive and select; stall-sweep.py calls select --all, which leaves nothing out
Copies: the pinned dispatch checkout carries all three files at one commit
Deliberate break: on main both redrives offer the refused ticket again and the pass starts nothing
Live check: bash -c 'export KIPI_ATTEMPTS="$(mktemp -d)/attempts.json" KIPI_NOTIFY=true; export KIPI_PICK_EXCLUDE="$(python3 q-system/.q-system/scripts/review-redrive.py --repo-dir . select --all | cut -f2 | xargs)"; python3 q-system/.q-system/scripts/review-redrive.py --repo-dir . select 2>&1 | grep "is left out of this pass"'

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A redrive refused in this tick is not picked again in it
