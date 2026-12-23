---
id: road-09-hold-writer
title: One function writes a hold, and it needs a reason, an ending and a next run
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - plugins/kipi-dsse/scripts/hold_rule.py
  - plugins/kipi-dsse/scripts/test_hold_rule.py
  - q-system/.q-system/scripts/linear-sync.py
  - q-system/.q-system/scripts/wait-has-consumer.py
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/tests/test_wait_has_consumer.py
  - q-system/.q-system/tests/test_hold_label_consumers.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_hold_rule.py
  - python3 -m pytest -q q-system/.q-system/tests/test_wait_has_consumer.py
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py"
gate_lifecycle: regression
depends_on: [road-03-prdos-takes-tickets, road-07-waits-on-evidence, road-30-learnings-at-close]
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-11 at=2026-12-23T02:04:20Z -->

# One function writes a hold, and it needs a reason, an ending and a next run

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 10 of 10 test holds missing one of the three parts are refused and 5 of 5 complete ones are written.

RUN step (the deployed path, output kept): From the pinned checkout, ask `linear-sync.py label` in its dry mode for one hold with no next run. It must refuse and name the missing part.

Linear ticket: ASK-7444. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Every script that sets a hold label goes through this function, proved by a test that lists the callers from the code
- [ ] The named script is asked whether it will take this item at its next run, not only whether it exists
- [ ] A hold whose ending has already happened is not a hold
