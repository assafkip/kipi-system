---
id: ASK-7405-public-hold
title: The fleet sync pushes no branch to a public repo
status: in-progress
priority: p1
parent_prd: linear:ASK-7405
allowed_files:
  - kipi-update.sh
  - q-system/.q-system/scripts/instance-mirror-push.py
  - q-system/.q-system/scripts/test/test-kipi-update-instance-ahead.sh
  - q-system/.q-system/scripts/test_instance_mirror_push.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_instance_mirror_push.py
  - bash q-system/.q-system/scripts/test/test-kipi-update-instance-ahead.sh
required_reviews: []
work_order: stated
run_step: "test \"$(python3 q-system/.q-system/scripts/instance-mirror-push.py --may-carry . origin)\" = public"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7405 finding=linear-dor at=2026-12-24T19:11:36Z -->

# The fleet sync pushes no branch to a public repo

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7405`

## Acceptance

The updater still updates every project on this machine, and it pushes its sync branch only to a private repo. 1. A repo that GitHub calls public gets no push and no PR, and the log says held. 2. A repo whose visibility cannot be read gets none either, and the run names it as one to ask again. 3. The project counts as updated, and the run's exit code and count stay the same.

## Work order

Outcome: The updater still updates every project on this machine, and it pushes its sync branch only to a private repo. 1. A repo that GitHub calls public gets no push and no PR, and the log says held. 2. A repo whose visibility cannot be read gets none either, and the run names it as one to ask again. 3. The project counts as updated, and the run's exit code and count stay the same.
Readers: kipi-update.sh, carry_unlanded_sync
Writers: none, the check only asks GitHub
Callers: lessons-daily.sh, which starts the updater
Copies: none
Deliberate break: Each of these must turn a test red: the updater pushes although the answer is public; the updater pushes when the answer is missing; one public push address among several counts as private.
Live check: test "$(python3 q-system/.q-system/scripts/instance-mirror-push.py --may-carry . origin)" = public

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The fleet sync pushes no branch to a public repo
