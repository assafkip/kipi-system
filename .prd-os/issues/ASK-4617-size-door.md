---
id: ASK-4617-size-door
title: One PR size counter, and the last door before the first review
status: closed
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/review-rounds.py
  - q-system/.q-system/scripts/review-redrive.py
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/linear-alert-triage.py
  - q-system/.q-system/scripts/lessons-daily.sh
  - q-system/.q-system/scripts/test_change_size.py
  - q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
  - q-system/.q-system/scripts/test/test-review-redrive-absent.py
  - q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - q-system/.q-system/scripts/test/test_linear_alert_triage.py
  - q-system/.q-system/scripts/test/test-review-reopen-refusal.sh
  - q-system/.q-system/scripts/test/test-review-round-cap.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_change_size.py -k "pr_size or pr_door or pr_rule"
  - bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
  - python3 q-system/.q-system/scripts/test/test-review-redrive-absent.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
required_reviews: []
work_order: stated
run_step: "bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T06:01:56Z -->

# One PR size counter, and the last door before the first review

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A new PR over 300 changed lines gets no first review and is told who cuts it.
1. change-size.py holds one limit and one counter. Tests count. .prd-os records, lock, generated and vendored files, and deleted or moved files do not.
2. pr-review-agent.sh refuses the first review of a new PR over the limit before any model runs. The refusal names the agent that opened the PR and how it cuts the parts.
3. Let through: a PR opened before the rule merged, a later round, a sync copy, and a written Size-exception reason, which is logged and shown on the PR.
4. A size that cannot be read lets the review go on, and the log says so.
5. A branch of the fleet worker is let through and logged until the worker has a step that cuts (the next part).

## Work order

Outcome: A new PR over 300 changed lines gets no first review and is told who cuts it. 1. change-size.py holds one limit and one counter. Tests count. .prd-os records, lock, generated and vendored files, and deleted or moved files do not. 2. pr-review-agent.sh refuses the first review of a new PR over the limit before any model runs. The refusal names the agent that opened the PR and how it cuts the parts. 3. Let through: a PR opened before the rule merged, a later round, a sync copy, and a written Size-exception reason, which is logged and shown on the PR. 4. A size that cannot be read lets the review go on, and the log says so. 5. A branch of the fleet worker is let through and logged until the worker has a step that cuts (the next part).
Readers: pr-review-agent.sh reads the counter, linear-worker.sh, converge.sh, pr-owner.py, review-redrive.py and cap-ladder.py read exit 14 and the refusal record as they do for a review cap, the size report (last part of the ticket) reads size-door.jsonl
Writers: review-rounds.py refuse stays the one writer of the refusal record, change-size.py --pr-door is the one writer of size-door.jsonl
Callers: every review goes through pr-review-agent.sh: kipi review, the worker, the ladder, pr-owner.py, the hosted reviewer
Copies: none found
Deliberate break: The call of size_door is taken out of pr-review-agent.sh; the light lane suite has to go red.
Live check: bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] One PR size counter, and the last door before the first review

## Amendments

### 2026-12-26T11:16:58Z
Reason: second reader refused b8a4200b: the carry fact, the refusal's next actor and the merge time live in review-risk-lib.sh, review-rounds.py and their readers

Before:
- allowed_files: ['q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/scripts/test_change_size.py -k "pr_size or pr_door"', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh

After:
- allowed_files: ['q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review-redrive.py', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'q-system/.q-system/scripts/test/test-review-redrive-absent.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/scripts/test/test-review-reopen-refusal.sh', 'q-system/.q-system/scripts/test/test-review-round-cap.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/scripts/test_change_size.py -k "pr_size or pr_door or pr_rule"', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'python3 q-system/.q-system/scripts/test/test-review-redrive-absent.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh

### 2026-12-26T11:25:16Z
Reason: same fault in two more readers of a refusal: linear-alert-triage.py and lessons-daily.sh

Before:
- allowed_files: ['q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review-redrive.py', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'q-system/.q-system/scripts/test/test-review-redrive-absent.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/scripts/test/test-review-reopen-refusal.sh', 'q-system/.q-system/scripts/test/test-review-round-cap.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/scripts/test_change_size.py -k "pr_size or pr_door or pr_rule"', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'python3 q-system/.q-system/scripts/test/test-review-redrive-absent.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh

After:
- allowed_files: ['q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review-redrive.py', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/linear-alert-triage.py', 'q-system/.q-system/scripts/lessons-daily.sh', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'q-system/.q-system/scripts/test/test-review-redrive-absent.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/scripts/test/test_linear_alert_triage.py', 'q-system/.q-system/scripts/test/test-review-reopen-refusal.sh', 'q-system/.q-system/scripts/test/test-review-round-cap.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/scripts/test_change_size.py -k "pr_size or pr_door or pr_rule"', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'python3 q-system/.q-system/scripts/test/test-review-redrive-absent.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
