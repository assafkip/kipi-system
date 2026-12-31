---
id: ASK-3829-other-held-untracked
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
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
still_open: "On main a held file under q-system that git does not track is committed as a sync and pushed: the reader of PR 1974 ran the fixture of test-kipi-update-holds.sh with a bare origin on 2026-12-30 and found the file on kipi-sync/main."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T03:34:39Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A held file counts only when the project has it committed as it stands, under q-system or plugins. Anything else is refused as before, so the sync never commits a file nobody committed. The readers of PR 1972 and PR 1974 found it. The root cause of PR 1968's three rounds is on file.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A held file counts only when the project has it committed as it stands, under q-system or plugins. Anything else is refused as before, so the sync never commits a file nobody committed. The readers of PR 1972 and PR 1974 found it. The root cause of PR 1968's three rounds is on file.
Readers: searched is_held_path, reject_untracked_config_collisions, untracked WIP; found the same exemption in the q-system collision check; missing: a check that the project has the file committed
Writers: none: the check only reads
Callers: lessons-daily.sh through kipi-update.sh; kipi update
Copies: ~/.local/state/kipi/jobs/com.kipi.lessons-daily/kipi-system, moved by its own job
Deliberate break: without the check of committed bytes case i has to go red
Live check: after the merge, kipi-update.sh --dry-run --only ASK_AI_consultant from the live copy still says HELD and is not refused

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T03:56:07Z
Reason: Review of PR 1974: a hold covers committed bytes only

Before:
- allowed_files: ['kipi-update.sh', 'q-system/.q-system/scripts/test/test-kipi-update-holds.sh', 'q-system/output/rca/rca-ask3829-sync-road-yml-three-rounds-2026-12-30.md']
- required_checks: ['bash q-system/.q-system/scripts/test/test-kipi-update-holds.sh']
- disallowed_files: []
- run_step: after the merge, kipi-update.sh --dry-run --only ASK_AI_consultant from the live copy still says HELD and is not refused

After:
- allowed_files: ['kipi-update.sh', 'q-system/.q-system/scripts/test/test-kipi-update-holds.sh', 'q-system/output/rca/rca-ask3829-sync-road-yml-three-rounds-2026-12-30.md']
- required_checks: ['bash q-system/.q-system/scripts/test/test-kipi-update-holds.sh']
- disallowed_files: []
- run_step: after the merge, kipi-update.sh --dry-run --only ASK_AI_consultant from the live copy still says HELD and is not refused
