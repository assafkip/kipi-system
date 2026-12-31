---
id: ASK-3829-sync-road-head
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - kipi-update.sh
  - q-system/.q-system/scripts/test/test-kipi-update-instance-ahead.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-kipi-update-instance-ahead.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, a preview of the updater for one real project from the live copy still names a pull request to its default branch"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "PR 1977 round 1, two minors: an uncommitted edit of project-road.yml reaches the carry branch; test-kipi-update-instance-ahead.sh ends with 'the carry did not add the road template' on 2026-12-30."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T06:31:02Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The sync takes the road judge's workflow and the settings template from the committed skeleton, as it does with q-system, and the text of the sync pull request names the workflow it adds.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The sync takes the road judge's workflow and the settings template from the committed skeleton, as it does with q-system, and the text of the sync pull request names the workflow it adds.
Readers: searched project-road.yml, settings-template.json, Only paths touched in the updater; found the two places of PR 1977's review and no third in the carry; missing: a read from HEAD
Writers: the updater writes the sync branch as before; no new writer
Callers: lessons-daily.sh runs the updater
Copies: ~/.local/state/kipi/jobs/com.kipi.lessons-daily/kipi-system, moved by its own job
Deliberate break: with the template read from the working tree the carry assertion goes red
Live check: after the merge, a preview of the updater for one real project from the live copy still names a pull request to its default branch

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
