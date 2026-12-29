---
id: ASK-3829-c4i-fake-green-2
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - .github/workflows/road.yml
  - q-system/.q-system/scripts/road-repair.py
  - q-system/.q-system/scripts/merge-bypass-gate.py
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/tests/test_road_repair.py
  - q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
  - q-system/.q-system/tests/test_road_repairs_list.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_ci_workflows.py
  - python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, pr-owner.py on the running copy sends the record of the throwaway pull request to a ticket once"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T09:22:25Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A green kipi/road that main's judge did not write opens nothing on the Mac, and none passes a merge unseen. 1. merge-bypass-gate.py asks GitHub's record of the run that the green names, with the function of part 1; no answer, or only a job that is called kipi/road, refuses the plain merge. 2. The look also reads pull requests merged in the last 26 hours and those of forks, and leaves kipi/road-fake once. 3. pr-owner.py sends each record to Sana once, asks again while no ticket was named, and switches auto merge off, because the job's token may not. A real green, and a merge from before the switch, stay as they are.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A green kipi/road that main's judge did not write opens nothing on the Mac, and none passes a merge unseen. 1. merge-bypass-gate.py asks GitHub's record of the run that the green names, with the function of part 1; no answer, or only a job that is called kipi/road, refuses the plain merge. 2. The look also reads pull requests merged in the last 26 hours and those of forks, and leaves kipi/road-fake once. 3. pr-owner.py sends each record to Sana once, asks again while no ticket was named, and switches auto merge off, because the job's token may not. A real green, and a merge from before the switch, stay as they are.
Readers: the merge gate reads the run a green names, pr-owner.py reads kipi/road-fake, Sana reads the ticket
Writers: road.yml writes kipi/road-fake, pr-owner.py writes road-repairs.jsonl and the alert
Callers: .github/workflows/road.yml, the PreToolUse hook merge-bypass-gate.py, the hourly job of pr-owner.py
Copies: every instance's q-system scripts, written by the fleet updater; only the skeleton has road.yml
Deliberate break: The merge gate no longer asks for the run; the three fakes and the missing answer have to go red.
Live check: after the merge, pr-owner.py on the running copy sends the record of the throwaway pull request to a ticket once

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
