---
id: ASK-7974-owner-no-close
title: pr-owner closes no red PR by age
status: in-progress
priority: p1
parent_prd: linear:ASK-7974
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/scripts/wait-has-consumer.py
  - q-system/.q-system/hold-label-consumers.json
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, the next hourly run logs no close of a PR with an open ticket; the three red lesson PRs due 2026-12-26 are still open after that time"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7974 finding=linear-dor at=2026-12-24T23:15:54Z -->

# pr-owner closes no red PR by age

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7974`

## Acceptance

pr-owner.py closes a red PR only when its ticket is completed or canceled, or when another PR replaced it. With an open ticket the PR stays open and the rework is asked again every 48 hours. With no ticket it waits for stall-sweep.py.

## Work order

Outcome: pr-owner.py closes a red PR only when its ticket is completed or canceled, or when another PR replaced it. With an open ticket the PR stays open and the rework is asked again every 48 hours. With no ticket it waits for stall-sweep.py.
Readers: linear-worker.sh reads the ticket the note goes to; wait-has-consumer.py lists pr-owner's actions
Writers: pr-owner.py is the one writer of its state.json
Callers: com.kipi.pr-owner, hourly
Copies: the job's own pinned checkout follows main
Deliberate break: Without the change the cases for an open ticket at 49, 200 and 2000 hours read a close, and the test fails.
Live check: after the merge, the next hourly run logs no close of a PR with an open ticket; the three red lesson PRs due 2026-12-26 are still open after that time

## Deliverables

<!-- Check each box when it ships. -->
- [ ] pr-owner closes no red PR by age
