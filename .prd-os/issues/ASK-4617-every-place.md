---
id: ASK-4617-every-place
title: An accepted finding carries the search for the same fault everywhere
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - plugins/kipi-dsse/scripts/issue_findings.py
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/commands/issue-closeout.md
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/scripts/same_fault.py
  - plugins/kipi-dsse/scripts/test_same_fault.py
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_same_fault.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py
required_reviews: []
work_order: stated
new_files:
  - plugins/kipi-dsse/scripts/same_fault.py
  - plugins/kipi-dsse/scripts/test_same_fault.py
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_same_fault.py.json
run_step: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T07:10:47Z -->

# An accepted finding carries the search for the same fault everywhere

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A finding cannot be recorded as repaired without the search that looked for the same fault everywhere.
1. issue_findings.py set-disposition accepted needs --search for a new blocker, major or minor in scope. Code runs it with git grep, never through a shell.
2. A search that cannot find the place the review named, in any of the last 50 commits of that file, is refused.
3. Every line the search still finds, the named one too, needs --place with one sentence: 'fixed: why it still matches' or 'not the same: reason'. The bare word fixed is refused there. Two lines with the same words are two places. A repair the search no longer finds needs only --search.
4. The stop gate, triage and close run the stored search again on the tree and refuse a hit without an answer.
5. Findings recorded before this change are not turned red.

## Work order

Outcome: A finding cannot be recorded as repaired without the search that looked for the same fault everywhere. 1. issue_findings.py set-disposition accepted needs --search for a new blocker, major or minor in scope. Code runs it with git grep, never through a shell. 2. A search that cannot find the place the review named, in any of the last 50 commits of that file, is refused. 3. Every line the search still finds, the named one too, needs --place with one sentence: 'fixed: why it still matches' or 'not the same: reason'. The bare word fixed is refused there. Two lines with the same words are two places. A repair the search no longer finds needs only --search. 4. The stop gate, triage and close run the stored search again on the tree and refuse a hit without an answer. 5. Findings recorded before this change are not turned red.
Readers: issue_runner.py _count_in_scope_pending, read by the stop gate, triage and close, the PR reviewer's next round reads the places from the findings file (next part of this ticket)
Writers: issue_findings.py stays the one writer of the findings file
Callers: /issue-closeout step 3 calls set-disposition, import-review adds its rows through issue_findings.py add
Copies: none found
Deliberate break: The call of same_fault.unanswered is taken out of _count_in_scope_pending; test_same_fault.py has to go red.
Live check: python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] An accepted finding carries the search for the same fault everywhere
