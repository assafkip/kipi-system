---
id: ASK-3829-c4j-picker
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/covers-lint.py
  - q-system/.q-system/scripts/test_change_size.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py
  - python3 q-system/.q-system/scripts/covers-lint.py
required_reviews: []
work_order: stated
new_files: []
run_step: "the next real pull request that touches a script shows test_lean_tree.py in its picked list"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T07:47:02Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

change-size.py picks a test that can read the whole repository however it does it: it lists files with git in any form, or it works out the repository root and may hand it to anything. A test that says what it covers stays off. The files of PR 1870 pick test_lean_tree.py.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: change-size.py picks a test that can read the whole repository however it does it: it lists files with git in any form, or it works out the repository root and may hand it to anything. A test that says what it covers stays off. The files of PR 1870 pick test_lean_tree.py.
Readers: capability-gate.py --diff-base, called by the plan job of validate.yml, covers-lint.py
Writers: change-size.py prints the picked list and writes nothing
Callers: .github/workflows/validate.yml, q-system/.q-system/scripts/capability-gate.py, q-system/.q-system/scripts/covers-lint.py
Copies: every instance's q-system scripts, written by the fleet updater
Deliberate break: The root rule is taken out again; the test that hands the root to a scanner has to go red. The git words are taken out; the list form has to go red.
Live check: the next real pull request that touches a script shows test_lean_tree.py in its picked list

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T08:15:20Z
Reason: review of PR 1880: covers-lint.py calls the same function and has to pass the path of the test

Before:
- allowed_files: ['q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/test_change_size.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py', 'python3 q-system/.q-system/scripts/covers-lint.py']
- disallowed_files: []
- run_step: the next real pull request that touches a script shows test_lean_tree.py in its picked list

After:
- allowed_files: ['q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/covers-lint.py', 'q-system/.q-system/scripts/test_change_size.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py', 'python3 q-system/.q-system/scripts/covers-lint.py']
- disallowed_files: []
- run_step: the next real pull request that touches a script shows test_lean_tree.py in its picked list
