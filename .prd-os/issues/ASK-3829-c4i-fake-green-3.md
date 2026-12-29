---
id: ASK-3829-c4i-fake-green-3
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/road-repair.py
  - q-system/.q-system/scripts/merge-bypass-gate.py
  - q-system/.q-system/tests/test_road_repair.py
  - q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
  - python3 q-system/.q-system/scripts/test_merge_bypass_gate.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, a look on main started by hand ends green and writes no kipi/road-fake on a merged pull request"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T10:03:57Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The two faults both readers named in PR #1888 are gone. 1. A merged pull request is recorded as a fake only when one of the greens its commit ever had was not the judge's; the judge's own pending, for example after a break-glass merge, makes no ticket. 2. The Mac's merge gate asks for the run and its jobs together, so a real green passes at 0.6 seconds a call, and a refusal names the real reason.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The two faults both readers named in PR #1888 are gone. 1. A merged pull request is recorded as a fake only when one of the greens its commit ever had was not the judge's; the judge's own pending, for example after a break-glass merge, makes no ticket. 2. The Mac's merge gate asks for the run and its jobs together, so a real green passes at 0.6 seconds a call, and a refusal names the real reason.
Readers: pr-owner.py reads kipi/road-fake, the merge gate's refusal is read by the session that asked
Writers: road.yml writes kipi/road-fake
Callers: .github/workflows/road.yml, the PreToolUse hook merge-bypass-gate.py
Copies: every instance's q-system scripts, written by the fleet updater; only the skeleton has road.yml
Deliberate break: The look takes every merged pending for a fake again; the two honest cases have to go red.
Live check: after the merge, a look on main started by hand ends green and writes no kipi/road-fake on a merged pull request

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
