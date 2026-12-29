---
id: ASK-3829-c3d-owed
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/tests/test_road_repairs_list.py
  - q-system/.q-system/scripts/stall-check.py
  - q-system/.q-system/tests/test_stall_check.py
  - q-system/.q-system/tests/test_pr_owner_stall_record.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py q-system/.q-system/tests/test_stall_check.py q-system/.q-system/tests/test_pr_owner_stall_record.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
required_reviews: []
work_order: stated
new_files: []
run_step: "a dry run on the real file answers for pull request 1838, the drill that was closed without a merge"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T09:25:23Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A pull request that was merged on the repair road without an order is not forgotten. For each row of road-repairs.jsonl pr-owner asks GitHub for the state now. A merged one is looked up on origin/main: a closed order with the line 'Owed for: PR #n' settles it, else one alert hands the case to Sana, once. Open rows are asked again, a pull request closed without a merge owes nothing, and a main that cannot be read hands out no case.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A pull request that was merged on the repair road without an order is not forgotten. For each row of road-repairs.jsonl pr-owner asks GitHub for the state now. A merged one is looked up on origin/main: a closed order with the line 'Owed for: PR #n' settles it, else one alert hands the case to Sana, once. Open rows are asked again, a pull request closed without a merge owes nothing, and a main that cannot be read hands out no case.
Readers: owed_orders() reads road-repairs.jsonl, which list_repairs() writes, linear-alert-triage.py takes the alert's ticket
Writers: pr-owner.py writes state.json, map owed
Callers: com.kipi.pr-owner.plist runs pr-owner.py --apply every hour
Copies: ~/.local/state/kipi/jobs/com.kipi.pr-owner/kipi-system, moved by kipi-job-pinned.sh
Deliberate break: an order that is still in progress settles the case; the case with the closed order has to go red.
Live check: a dry run on the real file answers for pull request 1838, the drill that was closed without a merge

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T09:27:40Z
Reason: The minor of PR 1886 round 2 is repaired here: stall-check keeps the commits of a paused repository for its tickets

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/tests/test_road_repairs_list.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: a dry run on the real file answers for pull request 1838, the drill that was closed without a merge

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/tests/test_road_repairs_list.py', 'q-system/.q-system/scripts/stall-check.py', 'q-system/.q-system/tests/test_stall_check.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py q-system/.q-system/tests/test_stall_check.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: a dry run on the real file answers for pull request 1838, the drill that was closed without a merge

### 2026-12-29T09:49:28Z
Reason: PR 1890 round 1: a fixed line settles an owed case, a closed PR is asked again; the neighbour test no longer reads this Mac's pause file

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/tests/test_road_repairs_list.py', 'q-system/.q-system/scripts/stall-check.py', 'q-system/.q-system/tests/test_stall_check.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py q-system/.q-system/tests/test_stall_check.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: a dry run on the real file answers for pull request 1838, the drill that was closed without a merge

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/tests/test_road_repairs_list.py', 'q-system/.q-system/scripts/stall-check.py', 'q-system/.q-system/tests/test_stall_check.py', 'q-system/.q-system/tests/test_pr_owner_stall_record.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py q-system/.q-system/tests/test_stall_check.py q-system/.q-system/tests/test_pr_owner_stall_record.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: a dry run on the real file answers for pull request 1838, the drill that was closed without a merge
