---
id: ASK-3829-r4h-carried-head
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_carried_head.py.json
  - q-system/.q-system/scripts/approved_waits.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/test/test-risk-seat-answer-stands.sh
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - q-system/.q-system/tests/test_carried_head.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_carried_head.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_carried_head.py.json
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - q-system/.q-system/tests/test_carried_head.py
run_step: "on the jobs' copy, approved_head_from_record of a throwaway record with carried_head prints the carried head"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T10:22:42Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The reviewer's carry of an approval over a clean order close also writes into the verdict record which head the approval now stands on (carried_head), with the head it came from beside it (carried_from); head_sha stays the commit a model read, and a carry counts as no review round. One rule, approval_head in approved_waits.py, answers for shell and Python. The readers that compare head_sha by themselves move to it in the next PR, order ASK-3829-r4h2-readers.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The reviewer's carry of an approval over a clean order close also writes into the verdict record which head the approval now stands on (carried_head), with the head it came from beside it (carried_from); head_sha stays the commit a model read, and a carry counts as no review round. One rule, approval_head in approved_waits.py, answers for shell and Python. The readers that compare head_sha by themselves move to it in the next PR, order ASK-3829-r4h2-readers.
Readers: approved_waits.approved_at for pr-owner.py, stall-sweep.py, cap-ladder.py and prepush-approved-head.py; review-risk-lib.sh promote and demote; linear-worker.sh round count
Writers: pr-review-agent.sh, after GitHub took the carried status
Callers: the reviewer run by linear-worker.sh, cap-ladder.py and pr-owner.py
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: approval_head answers head_sha for a carried record; the carried cases have to go red.
Live check: on the jobs' copy, approved_head_from_record of a throwaway record with carried_head prints the carried head

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
