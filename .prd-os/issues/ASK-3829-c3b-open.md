---
id: ASK-3829-c3b-open
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/scripts/wait-has-consumer.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_hold_label_consumers.py
required_reviews: []
work_order: stated
new_files: []
run_step: "a throwaway pull request of kipi-system gets its order pushed by open_an_order(), and the road judge no longer says 'no order of its own'"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T09:24:18Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A pull request without a PRD OS order gets one, once, then its review. 1. In a repository with road.yml, pr-owner asks the road judge; on 'no order of its own' it opens an order from the diff in a tree of its own, verifies it, pushes it on top of the author's commit and asks the review, in one pass. A second pass writes nothing more. 2. Without an open ticket it says once on the pull request what is missing; when the order's check refuses the change it says why, once per head. 3. A fork gets no order, no review and no comment, a paused project one line, and a branch of a session or a fleet script keeps its 48 hours. The title picks the ticket and nothing else, and the body is never read.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A pull request without a PRD OS order gets one, once, then its review. 1. In a repository with road.yml, pr-owner asks the road judge; on 'no order of its own' it opens an order from the diff in a tree of its own, verifies it, pushes it on top of the author's commit and asks the review, in one pass. A second pass writes nothing more. 2. Without an open ticket it says once on the pull request what is missing; when the order's check refuses the change it says why, once per head. 3. A fork gets no order, no review and no comment, a paused project one line, and a branch of a session or a fleet script keeps its 48 hours. The title picks the ticket and nothing else, and the body is never read.
Readers: spec-merge-gate.py --road reads the pushed order, a later seal reads the state folder orders/<repo>-pr-<n>
Writers: pr-owner.py writes state.json, the orders folder, one commit on the pull request's branch, one comment
Callers: com.kipi.pr-owner.plist runs pr-owner.py --apply every hour
Copies: ~/.local/state/kipi/jobs/com.kipi.pr-owner/kipi-system, moved by kipi-job-pinned.sh
Deliberate break: a fork is taken in too; the outsider cases have to go red.
Live check: a throwaway pull request of kipi-system gets its order pushed by open_an_order(), and the road judge no longer says 'no order of its own'

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T10:01:03Z
Reason: PR 1891 round 1: the new 15 minute wait gets its row in the clock list, and its test is a check

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py']
- disallowed_files: []
- run_step: a throwaway pull request of kipi-system gets its order pushed by open_an_order(), and the road judge no longer says 'no order of its own'

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_hold_label_consumers.py']
- disallowed_files: []
- run_step: a throwaway pull request of kipi-system gets its order pushed by open_an_order(), and the road judge no longer says 'no order of its own'

### 2026-12-29T10:13:53Z
Reason: PR 1891 round 2, second reader: wait-has-consumer.py lists the take-in as an act

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_hold_label_consumers.py']
- disallowed_files: []
- run_step: a throwaway pull request of kipi-system gets its order pushed by open_an_order(), and the road judge no longer says 'no order of its own'

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/scripts/wait-has-consumer.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_hold_label_consumers.py']
- disallowed_files: []
- run_step: a throwaway pull request of kipi-system gets its order pushed by open_an_order(), and the road judge no longer says 'no order of its own'
