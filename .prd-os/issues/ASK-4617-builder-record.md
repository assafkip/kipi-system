---
id: ASK-4617-builder-record
title: No model reviews code it built
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/model_route.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/tests/test_kimi_box.py
  - q-system/.q-system/tests/test_ticket_route.py
  - q-system/.q-system/scripts/test/test-review-chain.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_kimi_box.py -k "Door or Record"
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py -k "kimi or ergo or finished_build"
  - bash q-system/.q-system/scripts/test/test-review-chain.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_kimi_box.py -k \"Door or Record\""
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T22:35:38Z -->

# No model reviews code it built

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

No model reviews code it built, also when a lane committed that code under its own subject. 1. The build door (fleet-run.sh build) writes the repo and the branch of the tree into its build model= line in fleet-run.log. 2. built_by() in model_route.py reads those lines for the branch under review, next to the commit subjects it reads today. 3. A change with code and no record of its builder is not read by a Bedrock link; the chain goes to the next seat and the record says why. Text without a record is read as before. 4. pr-review-agent.sh hands the PR's head branch to the door. On 2026-12-26 Kimi built PR 1111 and approved it alone, because the lane wrote its own commit subject.

## Work order

Outcome: No model reviews code it built, also when a lane committed that code under its own subject. 1. The build door (fleet-run.sh build) writes the repo and the branch of the tree into its build model= line in fleet-run.log. 2. built_by() in model_route.py reads those lines for the branch under review, next to the commit subjects it reads today. 3. A change with code and no record of its builder is not read by a Bedrock link; the chain goes to the next seat and the record says why. Text without a record is read as before. 4. pr-review-agent.sh hands the PR's head branch to the door. On 2026-12-26 Kimi built PR 1111 and approved it alone, because the lane wrote its own commit subject.
Readers: model_route.py built_by() reads the build lines of fleet-run.log
Writers: fleet-run.sh build_log writes one line for each build whose output returns
Callers: pr-review-agent.sh calls fleet-run.sh review for every Bedrock link, fleet-run.sh asks model_route.py review-door
Copies: none found
Deliberate break: built_by() no longer reads the build lines; test_kimi_box.py has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_kimi_box.py -k "Door or Record"

## Deliverables

<!-- Check each box when it ships. -->
- [ ] No model reviews code it built
