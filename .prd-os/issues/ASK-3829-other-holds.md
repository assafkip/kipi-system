---
id: ASK-3829-other-holds
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - kipi-update-holds.json
  - kipi-update.sh
  - q-system/.q-system/scripts/test/test-kipi-update-holds.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-kipi-update-holds.sh.json
  - q-system/.q-system/capability/skeleton_only/q-system__.q-system__scripts__test__test-kipi-update-holds.sh.json
  - q-system/.q-system/test-seconds.json
  - q-system/.q-system/tests/separation/test_update_propagation.py
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-kipi-update-holds.sh
  - bash q-system/.q-system/scripts/test/test-kipi-update-plugin-excludes.sh
  - python3 q-system/.q-system/scripts/test/test-update-preservation-manifest.py
  - python3 -m pytest -q q-system/.q-system/tests/separation/test_update_propagation.py
required_reviews: []
work_order: stated
new_files:
  - kipi-update-holds.json
  - q-system/.q-system/scripts/test/test-kipi-update-holds.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-kipi-update-holds.sh.json
  - q-system/.q-system/capability/skeleton_only/q-system__.q-system__scripts__test__test-kipi-update-holds.sh.json
run_step: "after the merge, kipi-update.sh --dry-run --only ASK_AI_consultant from the live copy says HELD and is not refused"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "The sync still does not reach consulting. The preview of 2026-12-30 from the live copy, with the first refusal repaired by PR 1963 (kipi-update.sh --dry-run --only ASK_AI_consultant, log results/other-projects/dry-consulting.log), ended with REFUSING SYNC: 15 items in 8 files. The same preview of all projects refused one more project for 8 items."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T02:26:59Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A project that edited a shared file keeps that file when a row in kipi-update-holds.json names it, and the sync brings every other shared file. The sync guard refuses an edited file without a row as before. Builder: Kimi through fleet-run.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A project that edited a shared file keeps that file when a row in kipi-update-holds.json names it, and the sync brings every other shared file. The sync guard refuses an edited file without a row as before. Builder: Kimi through fleet-run.sh.
Readers: searched instance ahead, sync guard, preservation overrides, owned excludes, then hold, keep file, restore list, pinned file; found update-preservation-manifest.py, which refuses the whole project, its overrides file, which only lets a removal through, and rsync_owned_excludes and plugin_copy_rsync_flags, the two lists every copy step reads; missing: a way to keep one file and update the rest
Writers: kipi-update.sh reads the list and writes the project as before; the list is changed in a reviewed commit, its private twin in ~/.config/kipi by hand
Callers: lessons-daily.sh through kipi-update.sh; kipi update
Copies: ~/.local/state/kipi/jobs/com.kipi.lessons-daily/kipi-system, moved by its own job
Deliberate break: the plugin file is not put back, the project name is ignored, or a broken list reads as empty: cases b, e and f have to go red
Live check: after the merge, kipi-update.sh --dry-run --only ASK_AI_consultant from the live copy says HELD and is not refused

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T02:46:26Z
Reason: GitHub's tests job on PR 1972: the propagation fixture has to carry kipi-update-holds.json

Before:
- allowed_files: ['kipi-update-holds.json', 'kipi-update.sh', 'q-system/.q-system/scripts/test/test-kipi-update-holds.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-kipi-update-holds.sh.json', 'q-system/.q-system/capability/skeleton_only/q-system__.q-system__scripts__test__test-kipi-update-holds.sh.json', 'q-system/.q-system/test-seconds.json']
- required_checks: ['bash q-system/.q-system/scripts/test/test-kipi-update-holds.sh', 'bash q-system/.q-system/scripts/test/test-kipi-update-plugin-excludes.sh', 'python3 q-system/.q-system/scripts/test/test-update-preservation-manifest.py']
- disallowed_files: []
- run_step: after the merge, kipi-update.sh --dry-run --only ASK_AI_consultant from the live copy says HELD and is not refused

After:
- allowed_files: ['kipi-update-holds.json', 'kipi-update.sh', 'q-system/.q-system/scripts/test/test-kipi-update-holds.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-kipi-update-holds.sh.json', 'q-system/.q-system/capability/skeleton_only/q-system__.q-system__scripts__test__test-kipi-update-holds.sh.json', 'q-system/.q-system/test-seconds.json', 'q-system/.q-system/tests/separation/test_update_propagation.py']
- required_checks: ['bash q-system/.q-system/scripts/test/test-kipi-update-holds.sh', 'bash q-system/.q-system/scripts/test/test-kipi-update-plugin-excludes.sh', 'python3 q-system/.q-system/scripts/test/test-update-preservation-manifest.py', 'python3 -m pytest -q q-system/.q-system/tests/separation/test_update_propagation.py']
- disallowed_files: []
- run_step: after the merge, kipi-update.sh --dry-run --only ASK_AI_consultant from the live copy says HELD and is not refused
