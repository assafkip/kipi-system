---
id: ASK-7444-not-started
title: A job GitHub never started is a check that has not run
status: in-progress
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - kipi-dispatch-pinned.sh
  - q-system/.q-system/scripts/gh_read.py
  - q-system/.q-system/scripts/kipi-job-pinned.sh
  - q-system/.q-system/tests/test_gh_not_started.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_gh_not_started.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_gh_not_started.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_gh_not_started.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_gh_not_started.py.json
run_step: "python3 q-system/.q-system/scripts/gh_read.py --rerun"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T11:29:47Z -->

# A job GitHub never started is a check that has not run

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

## Acceptance

A job that GitHub never started reads as a check that has not run in the dispatcher's scripts, the red-CI redrive and the cap ladder, so it costs no attempt and no rung, and it runs again once when GitHub starts jobs again.

## Work order

Outcome: A job that GitHub never started reads as a check that has not run in the dispatcher's scripts, the red-CI redrive and the cap ladder, so it costs no attempt and no rung, and it runs again once when GitHub starts jobs again.
Readers: every script under a dispatcher tick, and every launchd job that kipi-job-pinned.sh starts through a login shell, reads gh through ghbin
Writers: gh_read.py is the one writer of its not-started records and of the reruns
Callers: kipi-dispatch-pinned.sh calls --rerun once a tick; cap-ladder.py, pr-owner.py and stall-sweep.py need no edit
Copies: the pinned dispatch checkout and each job's own checkout carry these files at main
Deliberate break: on main the reader hands an unstarted job on as FAILURE, and the redrive and the ladder count the PR as red
Live check: python3 q-system/.q-system/scripts/gh_read.py --rerun

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A job GitHub never started is a check that has not run
