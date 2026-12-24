---
id: ASK-7405-exact-copy
title: An exact copy from kipi-system is not judged a second time
status: in-progress
priority: p1
parent_prd: linear:ASK-7405
allowed_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_tests_on_github.py.json
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
  - q-system/.q-system/scripts/tests_on_github.py
  - q-system/.q-system/tests/test_tests_on_github.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_tests_on_github.py
  - bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
required_reviews: []
work_order: stated
run_step: "grep 'pytest:.*on GitHub (required check' \"$HOME/projects/kipi-system/q-system/output/lessons-daily.log\" | tail -3 | grep ."
---
<!-- generated-by: prd_split.py prd=linear:ASK-7405 finding=linear-dor at=2026-12-24T17:07:40Z -->

# An exact copy from kipi-system is not judged a second time

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7405`

## Acceptance

Files a project gets from kipi-system were tested and read there, so an exact copy costs no second test run and no high-risk review. 1. A sync PR that is an exact copy passes the risk check, also with more than 300 files. 2. Both commits the updater makes in a project leave the tests to GitHub when every file is proven to be kipi-system's. 3. A commit the updater did not make never passes, even with the same files. 4. A file the project edited itself is never replaced under this proof. 5. When kipi-system's checkout cannot be read, the tests run here.

## Work order

Outcome: Files a project gets from kipi-system were tested and read there, so an exact copy costs no second test run and no high-risk review. 1. A sync PR that is an exact copy passes the risk check, also with more than 300 files. 2. Both commits the updater makes in a project leave the tests to GitHub when every file is proven to be kipi-system's. 3. A commit the updater did not make never passes, even with the same files. 4. A file the project edited itself is never replaced under this proof. 5. When kipi-system's checkout cannot be read, the tests run here.
Readers: the pre-commit hook of each project, through verify.sh, which asks tests_on_github.py, pr-review-agent.sh, which reads the risk class for the second reader
Writers: kipi-update.sh makes the sync commits; it is not changed here
Callers: verify.sh, pr-review-agent.sh
Copies: skeleton_bytes.py answers the same question for a merge in checkout-follow.py; both read kipi-system's own git history
Deliberate break: Each of these must turn a test red: a commit the updater did not make passes; a file with a content kipi-system never had passes; an unreadable kipi-system checkout passes.
Live check: grep 'pytest:.*on GitHub (required check' "$HOME/projects/kipi-system/q-system/output/lessons-daily.log" | tail -3 | grep .

## Deliverables

<!-- Check each box when it ships. -->
- [ ] An exact copy from kipi-system is not judged a second time
