---
id: ASK-3829-r6b-ladder-alert
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/launchd-health-check.py
  - q-system/.q-system/scripts/test_launchd_health_check.py
  - q-system/.q-system/scripts/test/test_ladder_every_repo.py
  - q-system/.q-system/scripts/test_ask_7895_rework.py
  - q-system/.q-system/scripts/test_launchd_intent_verify.py
  - q-system/.q-system/tests/test_ticket_admission.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_every_repo.py
  - python3 q-system/.q-system/scripts/test_launchd_health_check.py
required_reviews: []
work_order: stated
run_step: "the scheduled launchd-health run on main prints NO_MOVER lines and files one ticket for Sana"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T03:41:24Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A silent ladder is reported to Sana. launchd-health-check.py alerts once per state change when com.kipi.cap-ladder is disabled, paused or not loaded, and when a change that used up its reviews had no mover for 24 hours. It asks this itself, so it also works with the ladder off. A repository GitHub did not list keeps its last answer, and an alert nobody took is sent again.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A silent ladder is reported to Sana. launchd-health-check.py alerts once per state change when com.kipi.cap-ladder is disabled, paused or not loaded, and when a change that used up its reviews had no mover for 24 hours. It asks this itself, so it also works with the ladder off. A repository GitHub did not list keeps its last answer, and an alert nobody took is sent again.
Readers: launchd-health-check.py run() reads cap-ladder.py unmoved()
Writers: launchd-health-check.py is the one writer of launchd-health-state.json; unmoved() writes nothing
Callers: com.kipi.launchd-health at 9:30 and 21:30
Copies: the pinned job checkout of com.kipi.launchd-health, moved by kipi-job-pinned.sh
Deliberate break: ladder_problems() returns its input; the case with the job disabled has to go red.
Live check: the scheduled launchd-health run on main prints NO_MOVER lines and files one ticket for Sana

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T07:48:30Z
Reason: Review round 1 of PR 1879, finding 1: three more tests call run() and have to stub the new check, so they belong to the order.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/launchd-health-check.py', 'q-system/.q-system/scripts/test_launchd_health_check.py', 'q-system/.q-system/scripts/test/test_ladder_every_repo.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_every_repo.py', 'python3 q-system/.q-system/scripts/test_launchd_health_check.py']
- disallowed_files: []
- run_step: the scheduled launchd-health run on main prints NO_MOVER lines and files one ticket for Sana

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/launchd-health-check.py', 'q-system/.q-system/scripts/test_launchd_health_check.py', 'q-system/.q-system/scripts/test/test_ladder_every_repo.py', 'q-system/.q-system/scripts/test_ask_7895_rework.py', 'q-system/.q-system/scripts/test_launchd_intent_verify.py', 'q-system/.q-system/tests/test_ticket_admission.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_every_repo.py', 'python3 q-system/.q-system/scripts/test_launchd_health_check.py']
- disallowed_files: []
- run_step: the scheduled launchd-health run on main prints NO_MOVER lines and files one ticket for Sana
