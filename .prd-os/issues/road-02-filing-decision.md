---
id: road-02-filing-decision
title: One decision says whether an alert line may become a ticket
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/alert-to-linear.py
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/exec_ticket_gate.py
  - q-system/.q-system/scripts/fleet-health-daily.py
  - q-system/.q-system/scripts/stall-sweep.py
  - q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py
  - q-system/.q-system/scripts/ticket_producers.py
  - q-system/.q-system/scripts/useless_tickets.py
  - q-system/.q-system/tests/test_alert_opens_no_ticket.py
  - q-system/.q-system/tests/test_alert_recovery_ask_2551.py
  - q-system/.q-system/tests/test_alert_to_linear.py
  - q-system/.q-system/tests/test_lessons_drift_report.py
  - q-system/.q-system/tests/test_linear_triage_health.py
  - q-system/.q-system/tests/test_no_unbuildable_tickets.py
  - q-system/.q-system/tests/test_ticket_admission.py
  - q-system/.q-system/tests/test_ticket_decision.py
  - q-system/.q-system/tests/ticket-decision-lines.json
  - q-system/.q-system/tests/ticket_decision_double.py
  - q-system/.q-system/ticket-producers.json
  - q-system/canonical/decisions.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_decision.py
  - python3 -m pytest -q q-system/.q-system/tests/test_no_unbuildable_tickets.py
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_admission.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-02-filing-decision.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_ticket_decision.py"
gate_lifecycle: regression
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-4 at=2026-12-23T11:58:48Z -->

# One decision says whether an alert line may become a ticket

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 0 of the 36 recorded bad lines file a ticket and 40 of the 40 recorded good lines do.

RUN step (the deployed path, output kept): In the pinned checkout, send one recorded bad line and one recorded good line through `alert-to-linear.py` in its dry mode and keep both answers.

Linear ticket: ASK-7789. Size: large.

Already moving: Is the open change 1479. Its own lane lands it.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The 36 bad lines are refused with a reason
- [ ] The 40 good lines pass
- [ ] Useless tickets are counted per source
