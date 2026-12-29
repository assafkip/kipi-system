---
id: ASK-3829-r6n-no-self-start
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/test/test-risk-seat-at-cap.sh
  - q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py
  - q-system/.q-system/scripts/test/test-review-round-cap.sh
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py
  - bash q-system/.q-system/scripts/test/test-review-round-cap.sh
  - bash q-system/.q-system/scripts/test/test-risk-seat-at-cap.sh
required_reviews: []
work_order: stated
run_step: "the log of start_after_run.py shows no request for com.kipi.cap-ladder from a review of its own run"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T05:16:09Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A review that the cap ladder started does not start the cap ladder again. cap-ladder.py run_logged() marks its children with KIPI_CAP_LADDER_RUN=1 and pr-review-agent.sh kick_cap_ladder() starts nothing under that mark. A cap met by any other review still starts it.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A review that the cap ladder started does not start the cap ladder again. cap-ladder.py run_logged() marks its children with KIPI_CAP_LADDER_RUN=1 and pr-review-agent.sh kick_cap_ladder() starts nothing under that mark. A cap met by any other review still starts it.
Readers: pr-review-agent.sh kick_cap_ladder() reads the mark
Writers: cap-ladder.py run_logged() sets it for its children
Callers: com.kipi.cap-ladder; every run of pr-review-agent.sh that reaches a cap
Copies: the pinned job checkout of com.kipi.cap-ladder, moved by kipi-job-pinned.sh
Deliberate break: kick_cap_ladder() ignores the mark; the case of the ladder's own review has to go red.
Live check: the log of start_after_run.py shows no request for com.kipi.cap-ladder from a review of its own run

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T05:33:48Z
Reason: Review round 1 of PR 1868, one minor: the ladder's mark must not reach the reader's own test runs, and the second reader must keep it. That needs review-risk-lib.sh and its test.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py', 'bash q-system/.q-system/scripts/test/test-review-round-cap.sh']
- disallowed_files: []
- run_step: the log of start_after_run.py shows no request for com.kipi.cap-ladder from a review of its own run

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/test/test-risk-seat-at-cap.sh', 'q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py', 'bash q-system/.q-system/scripts/test/test-review-round-cap.sh', 'bash q-system/.q-system/scripts/test/test-risk-seat-at-cap.sh']
- disallowed_files: []
- run_step: the log of start_after_run.py shows no request for com.kipi.cap-ladder from a review of its own run
