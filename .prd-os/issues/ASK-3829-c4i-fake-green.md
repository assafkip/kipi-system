---
id: ASK-3829-c4i-fake-green
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - .github/workflows/road.yml
  - q-system/.q-system/scripts/road-repair.py
  - q-system/.q-system/scripts/spec-merge-gate.py
  - q-system/.q-system/scripts/merge-bypass-gate.py
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - q-system/.q-system/tests/test_road_repair.py
  - q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
  - q-system/.q-system/tests/test_road_repairs_list.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py
  - python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_ci_workflows.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, a throwaway pull request gets a green from a pushed workflow; main's road.yml turns it to pending within minutes, and the record is on the commit; closed, never merged"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T07:36:46Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A green kipi/road that road.yml on main did not write is found and does not open the door. 1. The judge's status names its run; a green counts only when GitHub's own record of that run says road.yml on main, a job for this head, the step that says green, and a time inside that job. 2. When any workflow ends, and every 20 minutes, main's road.yml looks at the green ones: a fake on an open pull request gets pending with the reason, its auto merge goes off, and a record kipi/road-fake stays on the commit. A merged one gets the record too. 3. pr-owner.py on the Mac sends each record once to Sana. 4. merge-bypass-gate.py asks the same function before a merge. The real green stays untouched, and an unanswered question changes nothing.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A green kipi/road that road.yml on main did not write is found and does not open the door. 1. The judge's status names its run; a green counts only when GitHub's own record of that run says road.yml on main, a job for this head, the step that says green, and a time inside that job. 2. When any workflow ends, and every 20 minutes, main's road.yml looks at the green ones: a fake on an open pull request gets pending with the reason, its auto merge goes off, and a record kipi/road-fake stays on the commit. A merged one gets the record too. 3. pr-owner.py on the Mac sends each record once to Sana. 4. merge-bypass-gate.py asks the same function before a merge. The real green stays untouched, and an unanswered question changes nothing.
Readers: merge-bypass-gate.py reads the run a kipi/road green names, pr-owner.py reads kipi/road-fake
Writers: road.yml writes kipi/road and kipi/road-fake, pr-owner.py writes road-repairs.jsonl
Callers: .github/workflows/road.yml, the PreToolUse hook merge-bypass-gate.py, the hourly job of pr-owner.py
Copies: every instance's q-system scripts, written by the fleet updater; only the skeleton has road.yml
Deliberate break: The function that proves a green always says it is real; every fake case has to go red.
Live check: after the merge, a throwaway pull request gets a green from a pushed workflow; main's road.yml turns it to pending within minutes, and the record is on the commit; closed, never merged

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
