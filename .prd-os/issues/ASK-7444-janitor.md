---
id: ASK-7444-janitor
title: The janitor takes the made-up repos of shell tests, and a look no longer makes a folder young
status: in-progress
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - q-system/.q-system/scripts/disk_janitor.py
  - q-system/.q-system/tests/test_disk_janitor_test_repos.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_disk_janitor_test_repos.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_test_repos.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_disk_janitor_test_repos.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_disk_janitor_test_repos.py.json
run_step: "python3 q-system/.q-system/scripts/disk_janitor.py --dry --low-disk --rules tmp-test-repos --json"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T10:50:00Z -->

# The janitor takes the made-up repos of shell tests, and a look no longer makes a folder young

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

## Acceptance

Under low disk the janitor deletes a tmp.* folder that a known shell test left, once it is idle for 6 hours and no process works in it. It keeps the folder when a remote points outside it, when a repo in it starts from the first commit of a real repo of ours, when it holds a secret or an unknown name, and when anything in it cannot be read. Looking at a folder gives nothing in it a new date.

## Work order

Outcome: Under low disk the janitor deletes a tmp.* folder that a known shell test left, once it is idle for 6 hours; what could hold work stays, and looking at a folder gives nothing in it a new date.
Readers: com.kipi.disk-janitor and com.kipi.disk-janitor-floor run the installed copy ~/.config/kipi/disk_janitor.py
Writers: disk_janitor.py is the one writer of its log and the one that deletes
Callers: every rule that asks git_state() now ages its folders as the rule says; their other checks are unchanged
Copies: worktree-reaper.py refreshes the installed copy from the pinned checkout
Deliberate break: with a plain git status the test that a look keeps the date fails, and with any one of the gate's checks taken out its own test fails
Live check: python3 q-system/.q-system/scripts/disk_janitor.py --dry --low-disk --rules tmp-test-repos --json

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The janitor takes the made-up repos of shell tests, and a look no longer makes a folder young
