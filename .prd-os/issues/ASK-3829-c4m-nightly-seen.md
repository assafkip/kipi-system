---
id: ASK-3829-c4m-nightly-seen
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - .github/workflows/gates.yml
  - q-system/.q-system/scripts/gates-red-filer.py
  - q-system/.q-system/tests/test_gates_red_filer.py
  - q-system/.q-system/problem-classes.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_red_filer.py
required_reviews: []
work_order: stated
new_files: []
run_step: "a dry run of the filer over run 52521666904 files nothing"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T13:04:51Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

What the trial run and the last review of the spread nightly showed is repaired: a check that another workflow posted is no lost part, a red test that needs a Mac is not filed as not reproduced, and a night without a plan names its cause without a second red step.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: What the trial run and the last review of the spread nightly showed is repaired: a check that another workflow posted is no lost part, a red test that needs a Mac is not filed as not reproduced, and a night without a plan names its cause without a second red step.
Readers: fleet-health-daily.py reads the issues the filer opens
Writers: gates-red-filer.py is the only writer of those issues
Callers: gates.yml, jobs report-red and report-green
Copies: none: the workflow runs only in kipi-system
Deliberate break: The kipi/ prefix leaves the filter; the green nights of the fixture have to go red.
Live check: a dry run of the filer over run 52521666904 files nothing

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
