---
id: ASK-3829-c4p-mover
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/launchd-health-check.py
  - q-system/.q-system/scripts/alert-to-linear.py
  - q-system/.q-system/scripts/test/test_ladder_every_repo.py
  - q-system/.q-system/tests/test_alert_nightly_red_key.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_every_repo.py q-system/.q-system/tests/test_alert_nightly_red_key.py
  - python3 q-system/.q-system/scripts/test_launchd_health_check.py
required_reviews: []
work_order: stated
run_step: "launchd-health-check.py --dry on the merged copy prints the project and the changes per ticket"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T14:45:14Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A change that used up its reviews and has no mover is filed in the Linear project of its own repository, one ticket per project. A repository without a known project is filed where alerts go today and the ticket says so. One project that fails does not lose another, and a case an older combined ticket holds is not filed again.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A change that used up its reviews and has no mover is filed in the Linear project of its own repository, one ticket per project. A repository without a known project is filed where alerts go today and the ticket says so. One project that fails does not lose another, and a case an older combined ticket holds is not filed again.
Readers: alert-to-linear.py project_candidates() reads KIPI_ALERT_PROJECT; linear-alert-triage.py and linear-worker.sh read the ticket
Writers: launchd-health-check.py is the one writer of launchd-health-state.json; alert-to-linear.py files the ticket
Callers: com.kipi.launchd-health at 9:30 and 21:30
Copies: the pinned job checkout of com.kipi.launchd-health, moved by kipi-job-pinned.sh
Deliberate break: all rows go in one group again; the case with two repositories has to go red
Live check: launchd-health-check.py --dry on the merged copy prints the project and the changes per ticket

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
