---
id: ASK-3829-c4r-other-limits
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - .github/workflows/gates.yml
  - .github/workflows/heartbeat.yml
  - .github/workflows/reviewer-floor.yml
  - .github/workflows/reviewer-hosted.yml
  - .github/workflows/road.yml
  - .github/workflows/ticket-passes.yml
  - .github/workflows/validate.yml
  - .github/workflows/verify.yml
  - q-system/.q-system/tests/test_ci_workflows.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_ci_workflows.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py
required_reviews: []
work_order: stated
run_step: "verify, reviewer-floor, road and validate are green on a run with the limits in place"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T17:10:41Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

In every workflow each checkout step has a time limit shorter than its job's, and each job has a limit of its own, so a machine that hangs while it fetches the code fails in minutes. report-red in gates.yml gets 15 minutes for its checkout (a hung one has come back after 11.6), so a slow fetch on a red night does not lose the issue. Job names and required checks stay as they are.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: In every workflow each checkout step has a time limit shorter than its job's, and each job has a limit of its own, so a machine that hangs while it fetches the code fails in minutes. report-red in gates.yml gets 15 minutes for its checkout (a hung one has come back after 11.6), so a slow fetch on a red night does not lose the issue. Job names and required checks stay as they are.
Readers: GitHub's runner reads the limits; branch protection reads validate and verify; pr-owner.py reads a missing road answer
Writers: no script writes the workflow files
Callers: GitHub Actions: pull requests, pushes to main, the schedules, and workflow_dispatch
Copies: none: .github/workflows of the skeleton runs only on GitHub
Deliberate break: the limits are taken away from the workflows; the test has to go red for every file
Live check: verify, reviewer-floor, road and validate are green on a run with the limits in place

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
