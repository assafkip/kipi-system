---
id: road-07-waits-on-evidence
title: Waits end on evidence, not on a clock
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/capability_block_expiry.py
  - q-system/.q-system/scripts/ci-redrive.py
  - q-system/.q-system/scripts/com.kipi.linear-alert-triage.plist
  - q-system/.q-system/scripts/com.kipi.linear-dor.plist
  - q-system/.q-system/scripts/com.kipi.owner-assaf-route.plist
  - q-system/.q-system/scripts/linear-sync.py
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/stall-check.py
  - q-system/.q-system/scripts/test/test-ci-redrive.sh
  - q-system/.q-system/scripts/test/test-linear-requeue.py
  - q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/scripts/test/test-worker-state-round-trip.sh
  - q-system/.q-system/scripts/test/test_cap_ladder.py
  - q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py
  - q-system/.q-system/scripts/test/test_capability_route.py
  - q-system/.q-system/scripts/test/test_linear_alert_triage.py
  - q-system/.q-system/scripts/test/test_started_window_evidence.py
  - q-system/.q-system/scripts/wait-has-consumer.py
  - q-system/.q-system/terminal-states.json
  - q-system/.q-system/tests/test_capability_expiry_schedule.py
  - q-system/.q-system/tests/test_hold_label_consumers.py
  - q-system/.q-system/tests/test_stall_check.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_started_window_evidence.py
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_cap_ladder.py
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py"
gate_lifecycle: regression
depends_on: [road-01-red-base, road-02-filing-decision]
deliverables_count: 2
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-9 at=2026-12-23T00:34:18Z -->

# Waits end on evidence, not on a clock

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: `problem_classes.py number C05` falls from 45 to 0 over the 24 hours after the deploy, and 0 durations in the hold files lack a row.

RUN step (the deployed path, output kept): After the three plists are reinstalled, `launchctl kickstart gui/501/com.kipi.pr-owner` and read pr-owner.log: 0 fleet branches held only for their age.

Linear ticket: ASK-7444. Size: large.

Already moving: Is the open change 1489. It shares terminal-states.json with 1482 and cap-ladder.py with 1479, so it lands after them.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Each removed clock has a break that puts it back and goes red
- [ ] Every duration in a hold file has a reason and an ending
