---
id: ASK-3829-sync-road-file
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - kipi-update.sh
  - q-system/.q-system/project-road.yml
  - q-system/.q-system/road-files.json
  - q-system/.q-system/scripts/skeleton_bytes.py
  - q-system/.q-system/scripts/spec-merge-gate.py
  - q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py
  - q-system/.q-system/scripts/test/test-kipi-update-instance-ahead.sh
  - q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py
  - bash q-system/.q-system/scripts/test/test-kipi-update-instance-ahead.sh
  - bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
  - python3 -m pytest -q q-system/.q-system/tests/test_road_repair.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/project-road.yml
run_step: "after the merge, a dry run of kipi-update.sh for one real project without tests names a pull request to its default branch that adds .github/workflows/road.yml"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "PR 1968 was refused with these parts in it. The light lane answered pass for the road judge's own jobs until PR 1976, and the last read's suspicion about settings.json is real: on 2026-12-30 test-kipi-update-instance-ahead.sh showed the carry of an old case branch taking main's own hook out."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T05:32:27Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The fleet updater's sync pull request goes to a project's default branch and brings the road judge's workflow, and it can go green when kipi/road is required. A project's own edited road.yml stays and is named. A hook that main has and the checkout's old branch does not stays in settings.json. In a project without tests the sync is approved at once, and a small code change there is read by a model. Replaces PR 1968.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The fleet updater's sync pull request goes to a project's default branch and brings the road judge's workflow, and it can go green when kipi/road is required. A project's own edited road.yml stays and is named. A hook that main has and the checkout's old branch does not stays in settings.json. In a project without tests the sync is approved at once, and a small code change there is read by a model. Replaces PR 1968.
Readers: searched kipi-sync, carry_unlanded_sync, exact_copy, made_again, then every reader of check rows and of the workflow folder (the table of ASK-3829-one-tests-answer); found carry_unlanded_sync as the one that opens a sync PR and skeleton_bytes.py as owner of the byte proof; missing: a workflow file in the carry, and the settings merge in the judge
Writers: kipi-update.sh writes the sync branch as before; no new writer
Callers: lessons-daily.sh through kipi-update.sh; road-repair.py through the judge; pr-review-agent.sh through carry-ok
Copies: ~/.local/state/kipi/jobs/com.kipi.lessons-daily/kipi-system and ~/.local/state/kipi/dispatch/kipi-system, moved by their own jobs; the judge is read from main at each run
Deliberate break: the project path is compared with kipi-system's own road.yml, or settings.json is taken from the checkout's old branch: the new cases go red
Live check: after the merge, a dry run of kipi-update.sh for one real project without tests names a pull request to its default branch that adds .github/workflows/road.yml

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
