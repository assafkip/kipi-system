---
id: road-26-three-numbers
title: One command counts the three numbers that say whether the road works
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - plugins/kipi-dsse/scripts/road_numbers.py
  - plugins/kipi-dsse/scripts/test_road_numbers.py
  - plugins/kipi-dsse/scripts/fixtures/class-first-tickets.json
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_road_numbers.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-26-three-numbers.md
required_reviews: []
bypass_exempt: "A report, covered by test_road_numbers.py. Nothing is refused, so there is no gate to go around."
depends_on: [road-15-close-gate-reports]
deliverables_count: 4
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-1 at=2026-12-23T11:58:48Z -->

# One command counts the three numbers that say whether the road works

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: One run prints all three numbers from real records: classes stopped at the right station out of 24, Done tickets that came back within 7 days with sweep moves counted apart, and open tickets with closed and opened per week.

RUN step (the deployed path, output kept): `python3 plugins/kipi-dsse/scripts/road_numbers.py` from the pinned checkout. Keep the first output. It is the baseline before the switch.

Linear ticket: ASK-7785. Size: medium.

Added from the review of this document. The proof plan named three issues that did not count these numbers. The targets are 20 of 24, under 10 percent, and falling each week.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Replay: the first ticket of each of the 24 classes goes through the road's own refusals in a scratch copy. Each one is counted as refused, fixed or missed, with the station named
- [ ] Returns: a Done ticket that left Done within 7 days. A move made by the sweep is a separate column
- [ ] Queue: open now, and closed and opened for each of the last 8 weeks
- [ ] A number that could not be read prints NOT MEASURED, never 0. A station that is not built yet counts its classes as missed
