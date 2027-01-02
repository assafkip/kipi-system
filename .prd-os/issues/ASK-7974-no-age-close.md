---
id: ASK-7974-no-age-close
title: The stall sweep no longer closes a PR by age
status: in-progress
priority: p1
parent_prd: linear:ASK-7974
allowed_files:
  - q-system/.q-system/scripts/stall-sweep.py
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/tests/test_stall_sweep_stuck_prs.py
  - q-system/.q-system/tests/test_stall_sweep_chief_and_stubs.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_stall_sweep_stuck_prs.py q-system/.q-system/tests/test_stall_sweep_chief_and_stubs.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_stall_sweep_stuck_prs.py q-system/.q-system/tests/test_stall_sweep_chief_and_stubs.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7974 finding=linear-dor at=2026-12-24T22:30:00Z -->

# The stall sweep no longer closes a PR by age

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7974`

## Acceptance

stall-sweep.py closes no PR, however old its line is (RULE-2026-12-23-NOPRCOUNT). A PR nobody moved keeps its one line, and a push, review, check run or lane still clears it.

## Work order

Outcome: stall-sweep.py closes no PR, however old its line is. A PR nobody moved keeps its one line, and a push, review, check run or lane still clears it.
Readers: com.kipi.stall-sweep runs it hourly; launchd-health-check.py reads its exit code
Writers: stall-sweep.py stays the one writer of pr-lines.json
Callers: com.kipi.stall-sweep only
Copies: the job's own pinned checkout follows main
Deliberate break: with main's stall-sweep.py under the new tests, test_a_line_of_any_age_never_closes_its_pr and test_apply_files_the_line_and_never_closes fail
Live check: the first hourly run after the merge prints no "to close" count and closes nothing

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The stall sweep no longer closes a PR by age
