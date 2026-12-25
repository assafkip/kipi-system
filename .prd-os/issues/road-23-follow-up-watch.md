---
id: road-23-follow-up-watch
title: A merged fix is watched for 30 days, and the rate is kept per model
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/merge-survival.py
  - q-system/.q-system/scripts/test/test_merge_survival.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_survival.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-23-follow-up-watch.md
required_reviews: []
bypass_exempt: "A report, covered by test_merge_survival.py. Nothing is refused, so there is no gate to go around."
depends_on: [road-13-worker-joins]
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-25 at=2026-12-23T11:58:48Z -->

# A merged fix is watched for 30 days, and the rate is kept per model

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: Every merge of the last 30 days has one row with its builder, its rounds and whether a later fix touched it, and the rate per model is printed next to the 4.5 percent outside number.

RUN step (the deployed path, output kept): `python3 q-system/.q-system/scripts/merge-survival.py` from the pinned checkout. Keep the table.

Linear ticket: ASK-7785. Size: small.

New since the design. It is the fifth of the eight research changes.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A follow-up fix counts only when it names the first ticket or changes the same lines
- [ ] A merge that took many commits or rounds is checked first
- [ ] A model's rate is a number to read. It stops nothing
