---
id: ASK-3829-size-data
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/size-push-door.py
  - q-system/.q-system/scripts/test_change_size.py
  - q-system/.q-system/scripts/test_size_push_door.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/tests/test_cut_change.py
  - plugins/kipi-dsse/scripts/test_size_class_depth.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py q-system/.q-system/scripts/test_size_push_door.py q-system/.q-system/tests/test_cut_change.py
required_reviews: []
work_order: stated
new_files: []
run_step: "the jobs' copy of change-size.py counts the branch coconut-labs of ASK-8258 at under 5,000 lines instead of 21,650, and names no data file"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T06:36:58Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The 300-line limit counts what a reviewer reads as code. pr_uncounted in change-size.py, the one place every door asks, leaves out data, texts and page look, new or changed. Files that steer machines or agents, tests and fixtures, and a page or picture with its own script still count; in doubt a file counts. A data file that does not parse is refused at the push with its name. When more than 300 such lines are left out, the push runs gitleaks over the branch. Searched: pr_uncounted, PR_LOCKS, pr_size, pr_door, EXCLUDED. Found: change-size.py leaves out locks and records; pre-commit gitleaks and the client-name check read every file kind, but gitleaks runs in 3 repos only. Missing: data, texts, look, a parse check.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The 300-line limit counts what a reviewer reads as code. pr_uncounted in change-size.py, the one place every door asks, leaves out data, texts and page look, new or changed. Files that steer machines or agents, tests and fixtures, and a page or picture with its own script still count; in doubt a file counts. A data file that does not parse is refused at the push with its name. When more than 300 such lines are left out, the push runs gitleaks over the branch. Searched: pr_uncounted, PR_LOCKS, pr_size, pr_door, EXCLUDED. Found: change-size.py leaves out locks and records; pre-commit gitleaks and the client-name check read every file kind, but gitleaks runs in 3 repos only. Missing: data, texts, look, a parse check.
Readers: size-push-door.py, pr-review-agent.sh, linear-worker.sh, issue_runner.py and cut-change.py through pr_size or pr_door, ticket-cost-report.py through pr_uncounted
Writers: none, the counter only reads git
Callers: the pre-push hook hook.kipi-size-door in every covered repo, pr-review-agent.sh size_door
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the steering words taken out of the rule: a prompt file and a settings file stop counting, and the steering cases go red.
Live check: the jobs' copy of change-size.py counts the branch coconut-labs of ASK-8258 at under 5,000 lines instead of 21,650, and names no data file

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T07:00:43Z
Reason: 310 lines with the reviewer part, so that part moves to its own change

Before:
- allowed_files: ['q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/size-push-door.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/scripts/test_size_push_door.py', 'q-system/.q-system/scripts/test/test-review-large-pr-local-diff.sh']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py q-system/.q-system/scripts/test_size_push_door.py', 'bash q-system/.q-system/scripts/test/test-review-large-pr-local-diff.sh']
- disallowed_files: []
- run_step: the jobs' copy of change-size.py counts the branch coconut-labs of ASK-8258 at under 5,000 lines instead of 21,650, and names no data file

After:
- allowed_files: ['q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/size-push-door.py', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/scripts/test_size_push_door.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py q-system/.q-system/scripts/test_size_push_door.py']
- disallowed_files: []
- run_step: the jobs' copy of change-size.py counts the branch coconut-labs of ASK-8258 at under 5,000 lines instead of 21,650, and names no data file

### 2026-12-30T07:19:20Z
Reason: round 1: two fixtures and the reviewer's note belong to the change

Before:
- allowed_files: ['q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/size-push-door.py', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/scripts/test_size_push_door.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py q-system/.q-system/scripts/test_size_push_door.py']
- disallowed_files: []
- run_step: the jobs' copy of change-size.py counts the branch coconut-labs of ASK-8258 at under 5,000 lines instead of 21,650, and names no data file

After:
- allowed_files: ['q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/size-push-door.py', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/scripts/test_size_push_door.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/tests/test_cut_change.py', 'plugins/kipi-dsse/scripts/test_size_class_depth.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py q-system/.q-system/scripts/test_size_push_door.py q-system/.q-system/tests/test_cut_change.py']
- disallowed_files: []
- run_step: the jobs' copy of change-size.py counts the branch coconut-labs of ASK-8258 at under 5,000 lines instead of 21,650, and names no data file
