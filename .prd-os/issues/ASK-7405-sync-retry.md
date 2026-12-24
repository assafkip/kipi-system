---
id: ASK-7405-sync-retry
title: The fleet sync tries again until every project has main
status: in-progress
priority: p1
parent_prd: linear:ASK-7405
allowed_files:
  - AUTONOMOUS-SYSTEMS.md
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_fleet_sync_retry.py.json
  - q-system/.q-system/job-checkouts.json
  - q-system/.q-system/scripts/com.kipi.fleet-sync-retry.plist
  - q-system/.q-system/scripts/fleet-sync-retry.py
  - q-system/.q-system/tests/test_fleet_sync_retry.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-job-checkouts.py
  - python3 -m pytest -q q-system/.q-system/tests/test_fleet_sync_retry.py
required_reviews: []
work_order: diff
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_fleet_sync_retry.py.json
  - q-system/.q-system/scripts/com.kipi.fleet-sync-retry.plist
  - q-system/.q-system/scripts/fleet-sync-retry.py
  - q-system/.q-system/tests/test_fleet_sync_retry.py
---
<!-- generated-by: prd_split.py prd=linear:ASK-7405 finding=linear-dor at=2026-12-24T03:09:10Z -->

# The fleet sync tries again until every project has main

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7405`

## Acceptance

This is the first part of the ticket: the copy that carries the ticket setup to every project has to arrive.

1. A copy that failed, or a daily run that never started, is made up for the same day, with no lesson writing.
2. Success is read in the project's own files, never from the updater's exit code or words.
3. One project that fails holds no other and is tried again alone.
4. The same reason three times ends the retry. The updater's own leftovers are cleared by fleet-unblock.py. Anything else goes on ASK-6137, on the critical list, where linear-worker.sh takes it first.
5. It never runs beside the daily job or another updater.
6. On the deployed path: a planted failure in a scratch project is repaired by the job itself.

## Work order

built from the diff, readers/writers/callers/copies not stated.

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The retry script, its job and its test
- [ ] A dry run on a scratch project: a planted failure is repaired
