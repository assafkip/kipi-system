---
id: ASK-3829-c4q-checkout-limit
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - .github/workflows/gates.yml
  - .github/workflows/validate.yml
  - q-system/.q-system/tests/test_ci_workflows.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_ci_workflows.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_workflow.py
required_reviews: []
work_order: stated
run_step: "a validate.yml run on main is green with timeout-minutes on its checkout steps"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T16:35:00Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A GitHub machine that hangs while it fetches the code fails after 3 minutes at the checkout step, in every job of gates.yml and validate.yml, instead of holding the job until its 30 or 45 minute limit. The run still ends red. Job limits, job names and required checks stay as they are.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A GitHub machine that hangs while it fetches the code fails after 3 minutes at the checkout step, in every job of gates.yml and validate.yml, instead of holding the job until its 30 or 45 minute limit. The run still ends red. Job limits, job names and required checks stay as they are.
Readers: GitHub's runner reads the step limit; the validate job's join and gates-red-filer.py read the failed job
Writers: no script writes these two workflow files
Callers: GitHub Actions: pull requests and pushes to main (validate.yml), the nightly schedule (gates.yml)
Copies: none: .github/workflows of the skeleton runs only on GitHub
Deliberate break: the limit is taken away from one checkout step; the test has to go red
Live check: a validate.yml run on main is green with timeout-minutes on its checkout steps

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
