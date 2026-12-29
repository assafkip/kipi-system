---
id: ASK-3829-c4g-risk-list
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/review-tier.py
  - q-system/.q-system/scripts/test_review_risk.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test_review_risk.py
  - python3 q-system/.q-system/scripts/test_review_tier.py
required_reviews: []
work_order: stated
new_files: []
run_step: "the review of this order's own pull request says risk high and starts a second reader"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T06:48:34Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A change to the files that decide a merge on kipi/road, or that open and close the order it asks for, is graded high risk by review-tier.py, so it needs a second, different reader. Their neighbours and tests stay normal.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A change to the files that decide a merge on kipi/road, or that open and close the order it asks for, is graded high risk by review-tier.py, so it needs a second, different reader. Their neighbours and tests stay normal.
Readers: risk_hold in review-risk-lib.sh, called by pr-review-agent.sh
Writers: review-tier.py --risk prints the grade and writes nothing
Callers: q-system/.q-system/scripts/review-risk-lib.sh
Copies: every instance's q-system scripts, written by the fleet updater
Deliberate break: The class road_judge is taken out again; the eight road files have to go red.
Live check: the review of this order's own pull request says risk high and starts a second reader

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
