---
id: ASK-3829-c3d-owed-again-2
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/stall-check.py
  - q-system/.q-system/tests/test_road_repairs_list.py
  - q-system/.q-system/tests/test_stall_check.py
  - q-system/.q-system/tests/test_pr_owner_stall_record.py
  - q-system/output/rca/rca-ask3829-pr1890-three-rounds-2026-12-29.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py q-system/.q-system/tests/test_stall_check.py q-system/.q-system/tests/test_pr_owner_stall_record.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
required_reviews: []
work_order: stated
new_files: []
run_step: "a dry run on the real file answers for pull request 1838, the drill that was closed without a merge"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T10:16:16Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An owed case is a repair mark at the merged head and nothing else. A fake-green row of road-repairs.jsonl has its own case, and a pull request merged at a later head without the mark came with an order, so neither files an alert. A closed order with the line 'Owed for: PR #n' settles a case. The alert asks for a small pull request with the red case, for a change that is on main already gets no order of its own.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An owed case is a repair mark at the merged head and nothing else. A fake-green row of road-repairs.jsonl has its own case, and a pull request merged at a later head without the mark came with an order, so neither files an alert. A closed order with the line 'Owed for: PR #n' settles a case. The alert asks for a small pull request with the red case, for a change that is on main already gets no order of its own.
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

### 2026-12-29T11:18:00Z
Reason: the root cause of the three rounds goes with the repair

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/stall-check.py', 'q-system/.q-system/tests/test_road_repairs_list.py', 'q-system/.q-system/tests/test_stall_check.py', 'q-system/.q-system/tests/test_pr_owner_stall_record.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py q-system/.q-system/tests/test_stall_check.py q-system/.q-system/tests/test_pr_owner_stall_record.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: a dry run on the real file answers for pull request 1838, the drill that was closed without a merge

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/stall-check.py', 'q-system/.q-system/tests/test_road_repairs_list.py', 'q-system/.q-system/tests/test_stall_check.py', 'q-system/.q-system/tests/test_pr_owner_stall_record.py', 'q-system/output/rca/rca-ask3829-pr1890-three-rounds-2026-12-29.md']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py q-system/.q-system/tests/test_stall_check.py q-system/.q-system/tests/test_pr_owner_stall_record.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: a dry run on the real file answers for pull request 1838, the drill that was closed without a merge
