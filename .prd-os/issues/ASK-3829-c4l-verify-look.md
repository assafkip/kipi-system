---
id: ASK-3829-c4l-verify-look
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/road-repair.py
  - q-system/.q-system/tests/test_road_repair.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, main's look holds the throwaway draft PR 1896 by itself"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T10:47:58Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The look in main's road.yml also finds a green verify or validate that was not made by a job of its own file: it holds an open pull request with a pending status of that name, and leaves kipi/road-fake on the commit, also after a merge. Real ones stay untouched. The status of a green that looks too old names the known cause, a re-run of all jobs, and the button.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The look in main's road.yml also finds a green verify or validate that was not made by a job of its own file: it holds an open pull request with a pending status of that name, and leaves kipi/road-fake on the commit, also after a merge. Real ones stay untouched. The status of a green that looks too old names the known cause, a re-run of all jobs, and the button.
Readers: GitHub's protection of main reads the pending status, pr-owner.py reads kipi/road-fake
Writers: road.yml, job look, writes verify or validate as pending and kipi/road-fake
Callers: .github/workflows/road.yml, job look
Copies: every instance's q-system scripts, written by the fleet updater; only the skeleton has road.yml
Deliberate break: The look no longer compares the file of the run; the fakes from another workflow have to go red.
Live check: after the merge, main's look holds the throwaway draft PR 1896 by itself

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
