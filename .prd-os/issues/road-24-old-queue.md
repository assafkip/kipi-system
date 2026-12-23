---
id: road-24-old-queue
title: Every open ticket ends with an order, a valid hold or a closing receipt
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - plugins/kipi-dsse/scripts/work_order.py
  - plugins/kipi-dsse/scripts/test_work_order.py
  - q-system/.q-system/scripts/linear-dor-drafter.py
  - q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_work_order.py
  - python3 q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-24-old-queue.md
required_reviews: []
bypass_exempt: "It is a count over the board. The gates it reads are proved in road-09, road-11 and road-17."
depends_on: [road-17-closers-and-switch, road-19-class-study]
deliverables_count: 2
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-2 at=2026-12-23T11:58:48Z -->

# Every open ticket ends with an order, a valid hold or a closing receipt

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 100 percent of open tickets have a work order, a valid hold or a closing receipt. About 300 are open today.

RUN step (the deployed path, output kept): `python3 plugins/kipi-dsse/scripts/work_order.py census` from the pinned checkout, before and after. The count of tickets with none of the three is 0.

Linear ticket: ASK-3829. Size: medium.

The old tickets go down the road that exists by then. The drafter is in the file list because it picks what to write next.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A census command counts the open tickets in each of the three states, and lists the ones in none
- [ ] linear-dor-drafter.py asks work_order.py for its next ticket, and gets the oldest one that has none of the three
