---
id: ASK-3829-c4m-guard-ground
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/review-tier.py
  - q-system/.q-system/scripts/test_review_risk.py
  - q-system/.q-system/requirements-verify.txt
  - .github/workflows/ticket-passes.yml
  - .github/workflows/validate.yml
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test_review_risk.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_ci_workflows.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, PR 1895 is graded high and gets its second reader"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T10:50:42Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A change of any workflow that owns a required check, of lefthook.yml or of the push guard is graded high and gets two readers. PyYAML is installed wherever CI runs the push guard's tests.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A change of any workflow that owns a required check, of lefthook.yml or of the push guard is graded high and gets two readers. PyYAML is installed wherever CI runs the push guard's tests.
Readers: pr-review-agent.sh reads the grade and starts the second seat
Writers: none
Callers: review-risk-lib.sh, verify.yml, validate.yml and ticket-passes.yml install the package
Copies: every instance's q-system scripts, written by the fleet updater; only the skeleton has road.yml
Deliberate break: The new names leave the road_judge class; the five new cases have to go red.
Live check: after the merge, PR 1895 is graded high and gets its second reader

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
