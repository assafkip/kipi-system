---
id: ASK-3829-r6p-ladder-pause
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test_ladder_project_pause.py
  - q-system/.q-system/scripts/test/test_cap_ladder.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_ladder_project_pause.py.json
  - q-system/canonical/decisions.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_project_pause.py
required_reviews: []
work_order: stated
run_step: "the next com.kipi.cap-ladder run prints a ready line for a change of a paused project and climbs nothing there"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T04:18:18Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A project that has not started costs nothing. While .kipi-no-dispatch is in a project's path or its dispatch copy, cap-ladder.py names each capped change with one line (ready, waits for the project start: <file>) and spends no rung, no root cause analysis, no model and no review, closes and cancels nothing. When the file goes, the next run climbs it with no other step.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A project that has not started costs nothing. While .kipi-no-dispatch is in a project's path or its dispatch copy, cap-ladder.py names each capped change with one line (ready, waits for the project start: <file>) and spends no rung, no root cause analysis, no model and no review, closes and cancels nothing. When the file goes, the next run climbs it with no other step.
Readers: cap-ladder.py main() reads pr-owner.py pause_file(), the one reader of the pause file for both
Writers: none: a paused project writes nothing
Callers: com.kipi.cap-ladder every 2 hours
Copies: the pinned job checkout of com.kipi.cap-ladder, moved by kipi-job-pinned.sh
Deliberate break: pause_file() returns an empty string; the paused cases have to go red.
Live check: the next com.kipi.cap-ladder run prints a ready line for a change of a paused project and climbs nothing there

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T04:39:48Z
Reason: review round 1: the shared ladder copier in test_cap_ladder.py has to copy pr-owner.py

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test_ladder_project_pause.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_ladder_project_pause.py.json', 'q-system/canonical/decisions.md']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_project_pause.py']
- disallowed_files: []
- run_step: the next com.kipi.cap-ladder run prints a ready line for a change of a paused project and climbs nothing there

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test_ladder_project_pause.py', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_ladder_project_pause.py.json', 'q-system/canonical/decisions.md']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_project_pause.py']
- disallowed_files: []
- run_step: the next com.kipi.cap-ladder run prints a ready line for a change of a paused project and climbs nothing there
