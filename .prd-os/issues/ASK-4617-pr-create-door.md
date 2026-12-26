---
id: ASK-4617-pr-create-door
title: The size door before gh pr create
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_pr_create_size.py.json
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/client-name-pretool.py
  - q-system/.q-system/scripts/test_pr_create_size.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_pr_create_size.py q-system/.q-system/scripts/test_change_size.py
  - python3 q-system/.q-system/scripts/test/test-client-name-pretool.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_pr_create_size.py.json
  - q-system/.q-system/scripts/test_pr_create_size.py
run_step: "python3 -m pytest -q q-system/.q-system/scripts/test_pr_create_size.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T12:00:15Z -->

# The size door before gh pr create

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A `gh pr create` for a change over the limit is refused before the PR exists.
1. The refusal names the number, the biggest files and the way to cut. The number and the count are change-size.py's. A stacked PR is counted from the base it names, a draft like any other.
2. A branch whose PR is already open is not touched.
3. What cannot be counted (no counter, an unreadable folder or branch, another repo, a base origin does not have, GitHub silent) lets the command go on, says so to the agent and is written to size-door.jsonl. So are a written Size-exception and the fleet worker's branch.
4. A text that only names the command opens nothing and is not judged.

## Work order

Outcome: A `gh pr create` for a change over the limit is refused before the PR exists. 1. The refusal names the number, the biggest files and the way to cut. The number and the count are change-size.py's. A stacked PR is counted from the base it names, a draft like any other. 2. A branch whose PR is already open is not touched. 3. What cannot be counted (no counter, an unreadable folder or branch, another repo, a base origin does not have, GitHub silent) lets the command go on, says so to the agent and is written to size-door.jsonl. So are a written Size-exception and the fleet worker's branch. 4. A text that only names the command opens nothing and is not judged.
Readers: Claude Code runs client-name-pretool.py before a Bash command once proposals/client-name-pretool-user.json is applied, the size report reads size-door.jsonl
Writers: client-name-pretool.py appends to ~/.config/kipi/pr-reviews/size-door.jsonl, next to the review's door
Callers: main() of client-name-pretool.py calls check_pr_size for every Bash command that the name check let through, pr-review-agent.sh and change-size.py main() call pr_door without the new head argument, which stays HEAD
Copies: none found
Deliberate break: The hook's answer too-big is given exit 0; the refusal tests in test_pr_create_size.py have to go red.
Live check: python3 -m pytest -q q-system/.q-system/scripts/test_pr_create_size.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The size door before gh pr create
