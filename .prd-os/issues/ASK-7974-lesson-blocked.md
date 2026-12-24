---
id: ASK-7974-lesson-blocked
title: A landed lesson can close, and a blocked ticket is passed over
status: in-progress
priority: p1
parent_prd: linear:ASK-7974
allowed_files:
  - q-system/.q-system/scripts/lesson_held_check.py
  - q-system/.q-system/scripts/linear-sync.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/tests/test_lesson_held_check.py
  - q-system/.q-system/tests/test_done_refuses_lessons.py
  - q-system/.q-system/tests/test_worker_blocked_by.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_blocked_by.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_lesson_held_check.py q-system/.q-system/tests/test_done_refuses_lessons.py q-system/.q-system/tests/test_worker_blocked_by.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_worker_blocked_by.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_blocked_by.py.json
run_step: "bash q-system/.q-system/scripts/linear-worker.sh --limit 1"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7974 finding=linear-dor at=2026-12-24T23:27:52Z -->

# A landed lesson can close, and a blocked ticket is passed over

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7974`

## Acceptance

linear-sync.py done and the worker's already-done exit accept a learned-lesson ticket only when the code itself reads that a merged, reviewed PR put its lesson file with held_by or prose_accepted on main. The worker's fresh pick passes over a ticket that Linear says is blocked by an open ticket, except in a ring of blockers.

## Work order

Outcome: linear-sync.py done and the worker's already-done exit accept a learned-lesson ticket only when the code itself reads that a merged, reviewed PR put its lesson file with held_by or prose_accepted on main. The worker's fresh pick passes over a ticket that Linear says is blocked by an open ticket, except in a ring of blockers.
Readers: the worker log shows each ticket passed over and its blocker
Writers: linear-sync.py done is the one writer that moves a lesson to Done
Callers: linear-worker.sh already_done_exit; every worker pick
Copies: the dispatch checkout follows main
Deliberate break: Without the change the landed lesson is refused and the blocked ticket stays in the pool. With the review status ignored, the failure case is accepted.
Live check: after the merge, a dry worker run in kipi-system logs pick: skip lines for the tickets with an open blocker

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A landed lesson can close, and a blocked ticket is passed over
