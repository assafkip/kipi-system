---
id: road-20-filing-door
title: The filing door places the class, returns repeats to the old ticket and limits each run
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/alert-to-linear.py
  - q-system/.q-system/scripts/exec_ticket_gate.py
  - q-system/.q-system/scripts/dup_at_filing.py
  - q-system/.q-system/tests/test_dup_at_filing.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_dup_at_filing.py.json
  - q-system/.q-system/tests/test_alert_to_linear.py
  - q-system/.q-system/tests/test_alert_opens_no_ticket.py
  - q-system/.q-system/tests/test_ticket_decision.py
  - q-system/.q-system/hold-label-consumers.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_dup_at_filing.py
  - python3 -m pytest -q q-system/.q-system/tests/test_alert_to_linear.py
  - python3 -m pytest -q q-system/.q-system/tests/test_alert_opens_no_ticket.py
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_decision.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-20-filing-door.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_dup_at_filing.py"
gate_lifecycle: regression
depends_on: [road-18-waits-rest, road-19-class-study]
deliverables_count: 6
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-22 at=2026-12-23T11:58:48Z -->

# The filing door places the class, returns repeats to the old ticket and limits each run

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: On the last 7 recorded days of alerts: 0 exact duplicates open a second ticket, 100 percent of new tickets carry a class or the word new, and 0 good lines are lost.

RUN step (the deployed path, output kept): From the pinned checkout, send one recorded repeat through `alert-to-linear.py`. The old ticket is named and no new one is made.

Linear ticket: ASK-7789. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A repeat of a closed problem reopens the old ticket and counts as a return
- [ ] Only an exact match on file, pull request and ticket number counts as a duplicate. No model decides it
- [ ] One run of one detector opens at most one ticket. A third different alert in a day opens one ticket on the detector
- [ ] The 25 a day limit and the stop at 150 open tickets go in the same change
- [ ] Every rule that silences an alert has an end date
- [ ] Any new automatic close runs in report mode first
