---
id: road-10-pick-asks-classes
title: The pick asks the class ledger before it pays, and a stopped class gets its study in that slot
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-worker-next-actor.sh
  - q-system/.q-system/scripts/review-outcome-watch.py
  - q-system/.q-system/scripts/test/test_review_outcome_watch.py
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-next-actor.sh
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_review_outcome_watch.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-10-pick-asks-classes.md
required_reviews: []
bypass_check: "bash q-system/.q-system/scripts/test/test-worker-next-actor.sh"
gate_lifecycle: regression
depends_on: [road-01-red-base, road-35-builder-scratch, road-36b-builders-get-the-finding]
deliverables_count: 5
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-12 at=2026-12-23T11:58:48Z -->

# The pick asks the class ledger before it pays, and a stopped class gets its study in that slot

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: A third patch is refused at the pick in 5 of 5 replayed classes, and 0 of 20 tickets outside those classes are held.

RUN step (the deployed path, output kept): `kipi work --dry` prints the study line for one class that is stopped today, and `launchctl kickstart gui/501/com.kipi.review-outcome-watch` exits 0.

Linear ticket: ASK-7785. Size: medium.

Starts after: Waits for 1432, which edits linear-worker.sh.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The pick calls `problem_classes.py stop` after next_actor. Exit 1 stops the ticket and starts one study for that class
- [ ] One study at a time per fleet. Other stopped classes say which one they wait for
- [ ] Undoing the change that broke main is always allowed
- [ ] A missing Codex login moves the ticket to the next seat at once, with no 24 hour hold
- [ ] review-outcome-watch reads runs a day at a time, so no page is full
