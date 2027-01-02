---
id: road-21-hermetic-tests
title: A test cannot use the clock, the network or a live file unless it asks
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/test/test-worker-ready-cap.sh
  - q-system/.q-system/scripts/test/test-worker-refusal.sh
  - q-system/.q-system/scripts/test/test-worker-starts-review.sh
  - plugins/prd-os/skills/fable-discipline/scripts/fable-discipline-lint.py
  - plugins/prd-os/skills/fable-discipline/scripts/test_fable_discipline_lint.py
  - plugins/prd-os/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/prd-os/skills/fable-discipline/scripts/test_fable_discipline_lint.py
  - bash q-system/.q-system/scripts/test/test-worker-ready-cap.sh
  - bash q-system/.q-system/scripts/test/test-worker-refusal.sh
  - bash q-system/.q-system/scripts/test/test-worker-starts-review.sh
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-21-hermetic-tests.md
required_reviews: []
bypass_check: "python3 -m pytest -q plugins/prd-os/skills/fable-discipline/scripts/test_fable_discipline_lint.py"
gate_lifecycle: regression
depends_on: [road-01-red-base, road-03-prdos-takes-tickets, road-29-ask-ledger]
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-23 at=2026-12-23T11:58:48Z -->

# A test cannot use the clock, the network or a live file unless it asks

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 10 of 10 recorded tests that measured the machine are flagged, at most 2 of 40 good tests are, and the three worker tests give the same answer 20 times out of 20 on one commit.

RUN step (the deployed path, output kept): Write one test file that reads the real clock through the live hook in a scratch folder. The write is refused with the reason.

Linear ticket: ASK-7804. Size: medium.

1490 steadied the refusal test on 2026-12-22. This issue proves all three.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A test that reads the wall clock, opens a socket or names a live path is refused, unless its line says why
- [ ] Only new and changed test files are judged, so old ones do not stop anyone
- [ ] The three worker tests that change their answer between runs of one commit are made steady
