---
id: ASK-3829-c4m-nightly-split
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/capability-gate.py
  - q-system/.q-system/scripts/gate_parts.py
  - q-system/.q-system/scripts/test_gate_parts.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_gate_parts.py
required_reviews: []
work_order: stated
new_files: []
run_step: "the validate run of this PR itself, then gh workflow run gates.yml after the follow-up"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T12:08:47Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The splitter of validate.yml can also plan every declared test without a diff, and can run one pytest directory in M parts that hold every test file exactly once. A structure finding makes such a full plan red but never stops its tests. A plan with a diff base behaves as before.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The splitter of validate.yml can also plan every declared test without a diff, and can run one pytest directory in M parts that hold every test file exactly once. A structure finding makes such a full plan red but never stops its tests. A plan with a diff base behaves as before.
Readers: gates.yml, in the PR of order ASK-3829-c4m-nightly that follows
Writers: none beside the plan file it is told to write
Callers: validate.yml calls --plan-out with a base, run and join, unchanged
Copies: every instance's q-system scripts, written by the fleet updater
Deliberate break: A full plan with a structure finding is not written; the new case for a plan without a base has to go red.
Live check: the validate run of this PR itself, then gh workflow run gates.yml after the follow-up

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
