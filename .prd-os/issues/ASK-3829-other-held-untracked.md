---
id: ASK-3829-other-held-untracked
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - kipi-update.sh
  - q-system/.q-system/scripts/test/test-kipi-update-holds.sh
  - q-system/output/rca/rca-ask3829-sync-road-yml-three-rounds-2026-12-30.md
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-kipi-update-holds.sh
required_reviews: []
work_order: stated
new_files:
  - q-system/output/rca/rca-ask3829-sync-road-yml-three-rounds-2026-12-30.md
run_step: "after the merge, kipi-update.sh --dry-run --only ASK_AI_consultant from the live copy still says HELD and is not refused"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "A held plugin file that git does not track still refuses the sync: case i of test-kipi-update-holds.sh, run on 2026-12-30 against the merged kipi-update.sh, ends with 'untracked WIP collides with managed config: plugins/demo/shared.py'."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T03:34:39Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A held file that git does not track in the project no longer stops the sync. The reader of PR 1972 found it. The root cause of PR 1968's three rounds is on file.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A held file that git does not track in the project no longer stops the sync. The reader of PR 1972 found it. The root cause of PR 1968's three rounds is on file.
Readers: searched is_held_path, reject_untracked_config_collisions, untracked WIP; found the same exemption in the q-system collision check; missing: the one for .claude and plugins
Writers: none: the check only reads
Callers: lessons-daily.sh through kipi-update.sh; kipi update
Copies: ~/.local/state/kipi/jobs/com.kipi.lessons-daily/kipi-system, moved by its own job
Deliberate break: without the exemption case i has to go red
Live check: after the merge, kipi-update.sh --dry-run --only ASK_AI_consultant from the live copy still says HELD and is not refused

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
