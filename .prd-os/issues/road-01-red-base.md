---
id: road-01-red-base
title: A commit refused by a test already red on clean main is held, not charged
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_base_red.py.json
  - q-system/.q-system/scripts/attempts-ledger.py
  - q-system/.q-system/scripts/base_red.py
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/no-pr-reason-lib.sh
  - q-system/.q-system/scripts/test/fixtures/base-red/chief-pair-order.txt
  - q-system/.q-system/scripts/test/fixtures/base-red/outside-state.txt
  - q-system/.q-system/scripts/test/fixtures/base-red/own-change.txt
  - q-system/.q-system/scripts/test/test-converge.sh
  - q-system/.q-system/scripts/test/test-worker-ready-cap.sh
  - q-system/.q-system/scripts/test/test_base_red.py
  - q-system/.q-system/scripts/ticket_step0.py
  - q-system/.q-system/terminal-states.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_base_red.py
  - bash q-system/.q-system/scripts/test/test-converge.sh
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-01-red-base.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/scripts/test/test_base_red.py"
gate_lifecycle: regression
depends_on: [road-08b-cap-keeps-the-work]
deliverables_count: 2
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-3 at=2026-12-23T11:58:48Z -->

# A commit refused by a test already red on clean main is held, not charged

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 12 of 12 recorded red-main runs spend 0 attempts on replay, and one refusal caused by the ticket's own change still spends 1.

RUN step (the deployed path, output kept): Read the pinned worker log after the next refusal on a red main: the line names base_red.py and the attempts ledger shows the same count before and after. Until one occurs, run `python3 q-system/.q-system/scripts/base_red.py` from the pinned checkout on one recorded refusal and keep the output.

Linear ticket: ASK-7814. Size: medium.

BUILT on a branch, not merged: the cap ladder closed PR 1482 on 2026-12-22 at 5:00 PM Pacific. Its branch `sana/ask-7814-base-red` is kept at 8ba53e5b3. CI is green on it, and no review has read that commit. The refold in `road-08b-cap-keeps-the-work` reopens it. Then it needs one read by a tools seat, and `pr-owner.py` merges it. Take main in first, because `road-08b-cap-keeps-the-work` also edits terminal-states.json.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The 12 recorded runs replay with 0 attempts spent
- [ ] A test that is red because of the ticket's own change still counts as an attempt
