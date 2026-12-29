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
  - q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - q-system/.q-system/tests/test_road_repair.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py
  - python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_ci_workflows.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, a throwaway pull request gets a green from a pushed workflow; main's road.yml turns it to pending within minutes, and the record is on the commit; closed, never merged"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T08:20:37Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A green kipi/road that main's road.yml did not write is found and taken back. 1. The judge's status names its run. A green counts only when GitHub's own record of that run says road.yml, from main, a job named after this head, the step that runs only after a green, and a time inside that job. 2. When any workflow ends, and every 20 minutes, main's road.yml looks at the greens of open pull requests into main: a fake gets pending with the reason, and the record kipi/road-fake stays on the commit. 3. The real green stays untouched, a run that still goes on is asked again later, and a question GitHub did not answer changes nothing. Not in this part: the Mac's merge gate, merged pull requests, the alert and switching auto merge off.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A green kipi/road that main's road.yml did not write is found and taken back. 1. The judge's status names its run. A green counts only when GitHub's own record of that run says road.yml, from main, a job named after this head, the step that runs only after a green, and a time inside that job. 2. When any workflow ends, and every 20 minutes, main's road.yml looks at the greens of open pull requests into main: a fake gets pending with the reason, and the record kipi/road-fake stays on the commit. 3. The real green stays untouched, a run that still goes on is asked again later, and a question GitHub did not answer changes nothing. Not in this part: the Mac's merge gate, merged pull requests, the alert and switching auto merge off.
Readers: GitHub's branch protection, after the switch, part 2: merge-bypass-gate.py and pr-owner.py
Writers: road.yml writes kipi/road and kipi/road-fake
Callers: .github/workflows/road.yml
Copies: every instance's q-system scripts, written by the fleet updater; only the skeleton has road.yml
Deliberate break: The function that proves a green always says it is real; every fake case has to go red.
Live check: after the merge, a throwaway pull request gets a green from a pushed workflow; main's road.yml turns it to pending within minutes, and the record is on the commit; closed, never merged

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
