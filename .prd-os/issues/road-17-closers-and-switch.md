---
id: road-17-closers-and-switch
title: The other closers use the gate, then the gate is switched on
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/linear-alert-triage.py
  - q-system/.q-system/scripts/fleet-health-daily.py
  - q-system/.q-system/scripts/alert-to-linear.py
  - q-system/.q-system/scripts/spillover-linear-check.py
  - q-system/.q-system/scripts/linear-route-decide.py
  - q-system/.q-system/scripts/linear-triage.py
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - q-system/.q-system/tests/test_close_paths.py
  - q-system/.q-system/tests/test_alert_recovery_ask_2551.py
  - q-system/.q-system/tests/test_spillover_linear_check.py
  - q-system/.q-system/tests/test_linear_route_decide.py
  - q-system/.q-system/scripts/test/test_linear_alert_triage.py
  - q-system/.q-system/scripts/test/test-linear-triage.sh
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py
  - python3 -m pytest -q q-system/.q-system/tests/test_alert_recovery_ask_2551.py
  - python3 -m pytest -q q-system/.q-system/tests/test_spillover_linear_check.py
  - python3 -m pytest -q q-system/.q-system/tests/test_linear_route_decide.py
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_linear_alert_triage.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py"
gate_lifecycle: regression
depends_on: [road-07-waits-on-evidence, road-15-close-gate-reports, road-16-chief-closers, road-26-three-numbers]
deliverables_count: 7
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-27 at=2026-12-23T00:34:18Z -->

# The other closers use the gate, then the gate is switched on

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 0 tickets that closed after the switch stay Done for more than 15 minutes without a closing receipt, over 24 hours.

RUN step (the deployed path, output kept): After the switch, close one test ticket through each old closer. Read Linear back: each was moved at most once, and none stayed Done without a receipt.

Linear ticket: ASK-3829. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A recovered alert closes only on an ok from the alert's own check. Silence does not count
- [ ] The route job and the hand triage command can suggest and cannot close
- [ ] The three numbers are counted with road_numbers.py on the day of the switch, 7 days later and 14 days later, and each output is kept on ASK-3829
- [ ] The switch needs 20 sealed records and both closer issues done. Its date is written, and older tickets are left alone
- [ ] The lane that switches the gate on also turns off the Linear team setting that marks a ticket Done at merge, in the same step
- [ ] The closing station makes the live proof, so no ticket waits for a maker that does not exist
- [ ] More than 2 of 20 stops caused by the road itself puts the gate back to reporting
