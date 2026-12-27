---
id: ASK-4617-no-real-aws
title: No test can reach the real AWS
status: closed
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/model_route.py
  - q-system/.q-system/scripts/alert-to-linear.py
  - q-system/.q-system/tests/test_ticket_route.py
  - q-system/.q-system/tests/test_no_real_aws_in_tests.py
  - q-system/.q-system/tests/test_disk_refusal_names_the_folder.py
  - q-system/.q-system/tests/test_cleanup_merged_refs.py
  - q-system/.q-system/tests/test_checkout_follow_merge_ask_7062.py
  - q-system/.q-system/tests/test_claude_integrity_tripwire_provenance.py
  - gates/rule-gate/test_rule_gate_worktree_baseline.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_no_real_aws_in_tests.py
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-27T01:36:41Z -->

# No test can reach the real AWS

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

No test can reach the real AWS, whatever stand-ins it forgets. 1. model_route.py bedrock is the one place that hands out the AWS account, to bedrock_review.py (aws, Kimi) and to fleet-run.sh (opencode, Ergo). Below a test run it hands out a profile and a region that do not exist: aws stops at the profile, opencode at the region, whose host does not exist. 2. A call outside a test gets the row of model-routing.json as before. 3. A copy of model_route.py without its neighbours counts as a test run. 4. A third place that starts a Bedrock model turns a test red. Item 5 of the follow-up order of 2026-12-26, the minor of the read of PR 1777 at 7eef98f7.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: No test can reach the real AWS, whatever stand-ins it forgets. 1. model_route.py bedrock is the one place that hands out the AWS account, to bedrock_review.py (aws, Kimi) and to fleet-run.sh (opencode, Ergo). Below a test run it hands out a profile and a region that do not exist: aws stops at the profile, opencode at the region, whose host does not exist. 2. A call outside a test gets the row of model-routing.json as before. 3. A copy of model_route.py without its neighbours counts as a test run. 4. A third place that starts a Bedrock model turns a test red. Item 5 of the follow-up order of 2026-12-26, the minor of the read of PR 1777 at 7eef98f7.
Readers: bedrock_review.py _bedrock and fleet-run.sh bedrock_env read the answer of model_route.py bedrock
Writers: model-routing.json routes.bedrock holds the account; nothing writes it by itself
Callers: fleet-run.sh for every build and review on Bedrock, started by linear-worker.sh and pr-review-agent.sh
Copies: none found
Deliberate break: The bedrock verb hands out the real row also below a test; test_no_real_aws_in_tests.py has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] No test can reach the real AWS

## Amendments

### 2026-12-27T02:11:05Z
Reason: The review of ff9400c7 needs the shared process walk in alert-to-linear.py to say unknown apart from no

Before:
- allowed_files: ['q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/tests/test_ticket_route.py', 'q-system/.q-system/tests/test_no_real_aws_in_tests.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py', 'python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py

After:
- allowed_files: ['q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/alert-to-linear.py', 'q-system/.q-system/tests/test_ticket_route.py', 'q-system/.q-system/tests/test_no_real_aws_in_tests.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py', 'python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py

### 2026-12-27T02:12:20Z
Reason: Two more fixtures held a copy of the environment, the same fault as the blocker

Before:
- allowed_files: ['q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/alert-to-linear.py', 'q-system/.q-system/tests/test_ticket_route.py', 'q-system/.q-system/tests/test_no_real_aws_in_tests.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py', 'python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py

After:
- allowed_files: ['q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/alert-to-linear.py', 'q-system/.q-system/tests/test_ticket_route.py', 'q-system/.q-system/tests/test_no_real_aws_in_tests.py', 'q-system/.q-system/tests/test_disk_refusal_names_the_folder.py', 'q-system/.q-system/tests/test_cleanup_merged_refs.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py', 'python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py

### 2026-12-27T02:15:17Z
Reason: Three more fixtures held a copy of the environment, found by a search of the whole repo

Before:
- allowed_files: ['q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/alert-to-linear.py', 'q-system/.q-system/tests/test_ticket_route.py', 'q-system/.q-system/tests/test_no_real_aws_in_tests.py', 'q-system/.q-system/tests/test_disk_refusal_names_the_folder.py', 'q-system/.q-system/tests/test_cleanup_merged_refs.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py', 'python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py

After:
- allowed_files: ['q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/alert-to-linear.py', 'q-system/.q-system/tests/test_ticket_route.py', 'q-system/.q-system/tests/test_no_real_aws_in_tests.py', 'q-system/.q-system/tests/test_disk_refusal_names_the_folder.py', 'q-system/.q-system/tests/test_cleanup_merged_refs.py', 'q-system/.q-system/tests/test_checkout_follow_merge_ask_7062.py', 'q-system/.q-system/tests/test_claude_integrity_tripwire_provenance.py', 'gates/rule-gate/test_rule_gate_worktree_baseline.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py', 'python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_no_real_aws_in_tests.py
