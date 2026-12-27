---
id: ASK-4617-main-adds-tests
title: A closed PR stays green when main adds tests to a file its check names
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - plugins/kipi-dsse/scripts/ci_reverify.py
  - plugins/kipi-dsse/scripts/test_ticket_passes.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_ticket_passes.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_ticket_passes.py -k main_"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-27T04:53:38Z -->

# A closed PR stays green when main adds tests to a file its check names

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A closed PR stays green when main adds tests to a file that its check names. Scar: PR 1788 was approved by both readers and closed with 90 tests on its receipt; then main brought 2 more tests in test_small_change_rule.py, and GitHub refused the PR because 92 ran. The rule in ci_reverify.py: 1. When the test merge ran more tests of a check than the receipt names, the count to reach is that of the PR's own head, measured there by a run of the same check in a separate work tree of that commit, never typed. 2. It holds only when main brought the extra tests: a test file that the check names differs between the merge base of the PR and the base branch. If not, the PR is refused as today. 3. The whole merged set still has to run green once in the same job. 4. A receipt that names fewer tests than the PR's own head has is refused. 5. A PR that adds or removes tests itself after its receipt is refused as today. 6. If the count of the head cannot be measured, the PR is refused as today.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A closed PR stays green when main adds tests to a file that its check names. Scar: PR 1788 was approved by both readers and closed with 90 tests on its receipt; then main brought 2 more tests in test_small_change_rule.py, and GitHub refused the PR because 92 ran. The rule in ci_reverify.py: 1. When the test merge ran more tests of a check than the receipt names, the count to reach is that of the PR's own head, measured there by a run of the same check in a separate work tree of that commit, never typed. 2. It holds only when main brought the extra tests: a test file that the check names differs between the merge base of the PR and the base branch. If not, the PR is refused as today. 3. The whole merged set still has to run green once in the same job. 4. A receipt that names fewer tests than the PR's own head has is refused. 5. A PR that adds or removes tests itself after its receipt is refused as today. 6. If the count of the head cannot be measured, the PR is refused as today.
Readers: ci_reverify.py reads the counts of the receipt through ticket_passes.recheck, its only caller
Writers: issue_runner.py close and repeats write the counts into the receipt
Callers: .github/workflows/verify.yml runs ci_reverify.py on every pull request, on GitHub's test merge
Copies: none, ticket_passes.recheck has one caller
Deliberate break: The rule asks no longer whether main changed the test file; a new test has to go red. And: the count of the head is not measured but taken from the receipt; a new test has to go red.
Live check: python3 -m pytest -q plugins/kipi-dsse/scripts/test_ticket_passes.py -k main_

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A closed PR stays green when main adds tests to a file its check names
