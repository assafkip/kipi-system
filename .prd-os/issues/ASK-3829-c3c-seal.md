---
id: ASK-3829-c3c-seal
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/wait-has-consumer.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/tests/test_wait_has_consumer.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_hold_label_consumers.py q-system/.q-system/tests/test_wait_has_consumer.py
required_reviews: []
work_order: stated
new_files: []
run_step: "a throwaway pull request with an order of pr-owner is approved, sealed and pushed by seal_an_order(), and the road judge reads it green"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T10:33:02Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

Whoever opened an order closes it, and an unread check is asked again. 1. When a pull request with an order of pr-owner is approved at its head, green and mergeable, pr-owner verifies again if the head moved, closes the order with prd_road.py seal in a tree of its own, pushes it and lets the review carry the approval; the next pass merges. A refused close is said once on the pull request. An approval no model gave gets one full read. 2. When verify ended more than 15 minutes ago and the road judge wrote nothing at that head, pr-owner starts road.yml once per run for all of them; still unread in the next run, the run says it failed. A paused project gets neither.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Whoever opened an order closes it, and an unread check is asked again. 1. When a pull request with an order of pr-owner is approved at its head, green and mergeable, pr-owner verifies again if the head moved, closes the order with prd_road.py seal in a tree of its own, pushes it and lets the review carry the approval; the next pass merges. A refused close is said once on the pull request. An approval no model gave gets one full read. 2. When verify ended more than 15 minutes ago and the road judge wrote nothing at that head, pr-owner starts road.yml once per run for all of them; still unread in the next run, the run says it failed. A paused project gets neither.
Readers: seal reads the state folder orders/<repo>-pr-<n> that the take-in wrote, road.yml, input what=ask-open
Writers: pr-owner.py writes state.json, maps orders and road_asked, one commit on the pull request's branch, one comment
Callers: com.kipi.pr-owner.plist runs pr-owner.py --apply every hour
Copies: ~/.local/state/kipi/jobs/com.kipi.pr-owner/kipi-system, moved by kipi-job-pinned.sh
Deliberate break: the head pr-owner pushed waits 48 hours for its review; that case has to go red.
Live check: a throwaway pull request with an order of pr-owner is approved, sealed and pushed by seal_an_order(), and the road judge reads it green

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T10:49:11Z
Reason: PR 1894 round 1: the other caller of decide() is read the same way, and its test is a check

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/wait-has-consumer.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_hold_label_consumers.py']
- disallowed_files: []
- run_step: a throwaway pull request with an order of pr-owner is approved, sealed and pushed by seal_an_order(), and the road judge reads it green

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/wait-has-consumer.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/tests/test_wait_has_consumer.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_hold_label_consumers.py q-system/.q-system/tests/test_wait_has_consumer.py']
- disallowed_files: []
- run_step: a throwaway pull request with an order of pr-owner is approved, sealed and pushed by seal_an_order(), and the road judge reads it green
