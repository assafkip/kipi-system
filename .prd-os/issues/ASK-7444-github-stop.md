---
id: ASK-7444-github-stop
title: A stop at GitHub ends by itself, and what was missed runs again
status: in-progress
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - q-system/.q-system/scripts/gh_read.py
  - q-system/.q-system/scripts/fleet-full-suite-scan.py
  - q-system/.q-system/tests/test_github_stop.py
  - q-system/.q-system/tests/test_fleet_full_suite_scan.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_github_stop.py.json
  - q-system/output/rca/rca-github-stop-paused-by-hand-2026-12-24.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_github_stop.py
  - python3 -m pytest -q q-system/.q-system/tests/test_fleet_full_suite_scan.py
required_reviews: []
work_order: stated
run_step: "python3 q-system/.q-system/scripts/gh_read.py --rerun"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T20:48:21Z -->

# A stop at GitHub ends by itself, and what was missed runs again

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

## Acceptance

When GitHub starts no jobs, the fleet notices it, spends nothing on the checks that wait, builds and reviews on, and comes back by itself: it asks GitHub once an hour with one waiting run and then runs again what was missed, the nightly included.

## Work order

Outcome: When GitHub starts no jobs, the fleet notices it, spends nothing on the checks that wait, builds and reviews on, and comes back by itself: it asks GitHub once an hour with one waiting run and then runs again what was missed, the nightly included.
Readers: kipi-dispatch-pinned.sh runs gh_read.py --rerun once a tick, ci-redrive.py, cap-ladder.py, pr-owner.py, stall-sweep.py and the worker read checks through ghbin, com.kipi.fleet-full-suite-scan reads each repo's last nightly
Writers: gh_read.py is the one writer of the waiting records, the hourly question and the reruns
Callers: com.kipi.dispatch, every tick, com.kipi.fleet-full-suite-scan, daily
Copies: the pinned dispatch checkout carries gh_read.py at main; each launchd job's own checkout too
Deliberate break: never-asks: the hourly question is never sent, so the stop ends only when somebody pushes.
Live check: python3 q-system/.q-system/scripts/gh_read.py --rerun

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A stop at GitHub ends by itself, and what was missed runs again
