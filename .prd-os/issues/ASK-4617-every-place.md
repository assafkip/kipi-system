---
id: ASK-4617-every-place
title: An accepted finding carries the search for the same fault everywhere
status: closed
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
3. The place the review named needs one sentence in --rationale. Every line the search still finds needs its own --place path:line with one sentence: 'fixed: why it still matches' or 'not the same: reason'. The bare word fixed is refused there.
4. The stop gate, triage and close run the stored search again, on the last commit and on the tree, and refuse a hit without an answer. An answer counts for one line of one version of the file. Only this order's own findings file is left out. Anything git cannot read is a refusal.
5. Findings recorded before this change are not turned red.

## Work order

Outcome: A finding cannot be recorded as repaired without the search that looked for the same fault everywhere. 1. issue_findings.py set-disposition accepted needs --search for a new blocker, major or minor in scope. Code runs it with git grep, never through a shell. 2. A search that cannot find the place the review named, in any of the last 50 commits of that file, is refused. 3. The place the review named needs one sentence in --rationale. Every line the search still finds needs its own --place path:line with one sentence: 'fixed: why it still matches' or 'not the same: reason'. The bare word fixed is refused there. 4. The stop gate, triage and close run the stored search again, on the last commit and on the tree, and refuse a hit without an answer. An answer counts for one line of one version of the file. Only this order's own findings file is left out. Anything git cannot read is a refusal. 5. Findings recorded before this change are not turned red.
Readers: issue_runner.py _count_in_scope_pending, read by the stop gate, triage and close, the PR reviewer's next round reads the places from the findings file (next part of this ticket)
Writers: issue_findings.py stays the one writer of the findings file
Callers: /issue-closeout step 3 calls set-disposition, import-review adds its rows through issue_findings.py add
Copies: none found
Deliberate break: The call of same_fault.unanswered is taken out of _count_in_scope_pending; test_same_fault.py has to go red.
Live check: python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] An accepted finding carries the search for the same fault everywhere

## Amendments

### 2026-12-26T07:10:47Z
Reason: Coordinator decision: the bare word fixed is refused while the line still matches

Before:
- allowed_files: ['plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/scripts/same_fault.py', 'plugins/kipi-dsse/scripts/test_same_fault.py', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_same_fault.py.json']
- required_checks: ['python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py']
- disallowed_files: []
- run_step: python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py

After:
- allowed_files: ['plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/scripts/same_fault.py', 'plugins/kipi-dsse/scripts/test_same_fault.py', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_same_fault.py.json']
- required_checks: ['python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py']
- disallowed_files: []
- run_step: python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py

### 2026-12-26T09:12:57Z
Reason: Third round: one function decides, an answer is bound to one line of the committed file; acceptance 3 and 4 say so

Before:
- allowed_files: ['plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/scripts/same_fault.py', 'plugins/kipi-dsse/scripts/test_same_fault.py', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_same_fault.py.json']
- required_checks: ['python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py']
- disallowed_files: []
- run_step: python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py

After:
- allowed_files: ['plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/scripts/same_fault.py', 'plugins/kipi-dsse/scripts/test_same_fault.py', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_same_fault.py.json']
- required_checks: ['python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py']
- disallowed_files: []
- run_step: python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py
