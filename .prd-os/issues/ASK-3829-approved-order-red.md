---
id: ASK-3829-approved-order-red
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/prepush-approved-head.py
  - plugins/kipi-dsse/scripts/prd_road.py
  - q-system/.q-system/tests/test_prepush_approved_head.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - q-system/.q-system/problem-classes.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_approved_head.py
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py
required_reviews: []
work_order: stated
new_files: []
run_step: "the repair 3fdec03f7 of PR 1941, refused on 2026-12-30, is pushed through the hook"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T10:04:45Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An approved head whose order check is red can be repaired. The push check refused the repair, and the order cannot close without it, so the change stayed for ever: measured on a copy of main f1229e135 with the real push check, 5 repairs and 5 refused pushes. 1. prd_road.py verify writes the commit and the reason down next to the order's state when the order's own check fails there, and takes it away when the same order passes. 2. The push check lets a repair go on when that record names the approved commit, or when GitHub shows a finished red run of ticket-passes.yml on that commit's code. 3. A run of another commit, a cancelled run and one still running do not count; a push of minors is still refused. The new head gets a new read, as for any red test. Searched on origin/main: approved head, order red, check red, verify-refused, refused commit, red_run; found: prepush-approved-head.py owns the refusal and reads only the checks of the PR, ticket_passes.py red_run finds a red run, prd_road.py verify is the one door to the order's check, the attempts ledger keeps the reason without a commit. Missing: the commit of the refusal, and the question at the push.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An approved head whose order check is red can be repaired. The push check refused the repair, and the order cannot close without it, so the change stayed for ever: measured on a copy of main f1229e135 with the real push check, 5 repairs and 5 refused pushes. 1. prd_road.py verify writes the commit and the reason down next to the order's state when the order's own check fails there, and takes it away when the same order passes. 2. The push check lets a repair go on when that record names the approved commit, or when GitHub shows a finished red run of ticket-passes.yml on that commit's code. 3. A run of another commit, a cancelled run and one still running do not count; a push of minors is still refused. The new head gets a new read, as for any red test. Searched on origin/main: approved head, order red, check red, verify-refused, refused commit, red_run; found: prepush-approved-head.py owns the refusal and reads only the checks of the PR, ticket_passes.py red_run finds a red run, prd_road.py verify is the one door to the order's check, the attempts ledger keeps the reason without a commit. Missing: the commit of the refusal, and the question at the push.
Readers: prepush-approved-head.py at each push onto an approved head
Writers: prd_road.py verify, the one writer of kipi-order-red in the git folder
Callers: lefthook.yml pre-push, linear-worker.sh road_call verify
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: The push check does not ask for the order's red; the push of a repair onto such a head has to be refused in the test.
Live check: the repair 3fdec03f7 of PR 1941, refused on 2026-12-30, is pushed through the hook

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T10:14:44Z
Reason: The problem-class check matched the words 'approved head' (C01, a head nobody reviewed); its own way out is a named exemption in problem-classes.json

Before:
- allowed_files: ['q-system/.q-system/scripts/prepush-approved-head.py', 'plugins/kipi-dsse/scripts/prd_road.py', 'q-system/.q-system/tests/test_prepush_approved_head.py', 'plugins/kipi-dsse/scripts/test_prd_road.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_approved_head.py', 'python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py']
- disallowed_files: []
- run_step: the repair 3fdec03f7 of PR 1941, refused on 2026-12-30, is pushed through the hook

After:
- allowed_files: ['q-system/.q-system/scripts/prepush-approved-head.py', 'plugins/kipi-dsse/scripts/prd_road.py', 'q-system/.q-system/tests/test_prepush_approved_head.py', 'plugins/kipi-dsse/scripts/test_prd_road.py', 'q-system/.q-system/problem-classes.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_approved_head.py', 'python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py']
- disallowed_files: []
- run_step: the repair 3fdec03f7 of PR 1941, refused on 2026-12-30, is pushed through the hook
