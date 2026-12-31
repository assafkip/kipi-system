---
id: ASK-3829-other-road-yml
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
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/scripts/test_review_risk.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py
  - bash q-system/.q-system/scripts/test/test-kipi-update-instance-ahead.sh
  - python3 -m pytest -q q-system/.q-system/tests/test_road_repair.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - python3 q-system/.q-system/scripts/test_review_risk.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/project-road.yml
run_step: "after the merge, a dry run of kipi-update.sh for one project names a pull request to its default branch, and road-replay.py shows 0 differ"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T01:21:20Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The fleet updater's sync pull request goes to a project's default branch and brings the road judge's workflow, and it can go green when kipi/road is required: the workflow counts as an exact copy of its template, and the updater's own merge of settings.json is proven by making it again. A project's own edited road.yml stays and is named. Builder: Kimi through fleet-run.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The fleet updater's sync pull request goes to a project's default branch and brings the road judge's workflow, and it can go green when kipi/road is required: the workflow counts as an exact copy of its template, and the updater's own merge of settings.json is proven by making it again. A project's own edited road.yml stays and is named. Builder: Kimi through fleet-run.sh.
Readers: searched kipi-sync, sync carry, carry_unlanded_sync, exact_copy, then road.yml, workflow, default branch, made_again; found carry_unlanded_sync as the one that opens a sync PR, skeleton_bytes.py as owner of the byte proof, exact_copy in the judge, and closed PR 1646, whose default-branch repair is taken over here; missing: a workflow file in the carry, and the settings merge in the judge
Writers: kipi-update.sh writes the sync branch as before; no new writer
Callers: lessons-daily.sh through kipi-update.sh; road-repair.py through the judge; pr-review-agent.sh through carry-ok
Copies: ~/.local/state/kipi/jobs/com.kipi.lessons-daily/kipi-system and ~/.local/state/kipi/dispatch/kipi-system, moved by their own jobs; the judge is read from main at each run
Deliberate break: the project path is compared with kipi-system's own road.yml, or the carry keeps the checkout's branch: the new cases have to go red
Live check: after the merge, a dry run of kipi-update.sh for one project names a pull request to its default branch, and road-replay.py shows 0 differ

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
