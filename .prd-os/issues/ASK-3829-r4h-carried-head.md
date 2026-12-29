---
id: ASK-3829-r4h-carried-head
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/test/test-review-chain.sh
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_carried_head.py.json
  - q-system/.q-system/scripts/approved_waits.py
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/scripts/prepush-approved-head.py
  - q-system/.q-system/scripts/rearm-degraded-approvals.sh
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/test/test-risk-seat-answer-stands.sh
  - q-system/.q-system/tests/test_carried_head.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_carried_head.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_carried_head.py.json
  - q-system/.q-system/tests/test_carried_head.py
run_step: "on the jobs' copy, approved_head_from_record of a throwaway record with carried_head prints the carried head"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T10:22:42Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

One rule, approval_head in approved_waits.py, says at which head an approval stands: the commit a model read, or the head it was carried to (carried_head with carried_from beside it in the verdict record). Shell and Python ask it, and every gate that compared head_sha by itself uses it. A carry counts as no review round, and a second reader's refusal at a carried head takes the approval back. The one writer of the two fields, the carry in pr-review-agent.sh, comes next in order ASK-3829-r4h2-writer; until then every answer is the one of today.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One rule, approval_head in approved_waits.py, says at which head an approval stands: the commit a model read, or the head it was carried to (carried_head with carried_from beside it in the verdict record). Shell and Python ask it, and every gate that compared head_sha by itself uses it. A carry counts as no review round, and a second reader's refusal at a carried head takes the approval back. The one writer of the two fields, the carry in pr-review-agent.sh, comes next in order ASK-3829-r4h2-writer; until then every answer is the one of today.
Readers: linear-worker.sh, converge.sh, rearm-degraded-approvals.sh, cap-ladder.py, prepush-approved-head.py, review-risk-lib.sh, and pr-owner.py and stall-sweep.py through approved_at
Writers: none here; pr-review-agent.sh in order ASK-3829-r4h2-writer
Callers: the reviewer run by linear-worker.sh, cap-ladder.py and pr-owner.py
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: approval_head answers head_sha for a carried record; the carried cases have to go red.
Live check: on the jobs' copy, approved_head_from_record of a throwaway record with carried_head prints the carried head

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T10:29:35Z
Reason: Review round 1: the readers belong with the rule, so they come in and the writer goes to order ASK-3829-r4h2-writer

Before:
- allowed_files: ['q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_carried_head.py.json', 'q-system/.q-system/scripts/approved_waits.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/test/test-risk-seat-answer-stands.sh', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/tests/test_carried_head.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_carried_head.py']
- disallowed_files: []
- run_step: on the jobs' copy, approved_head_from_record of a throwaway record with carried_head prints the carried head

After:
- allowed_files: ['q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_carried_head.py.json', 'q-system/.q-system/scripts/approved_waits.py', 'q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/prepush-approved-head.py', 'q-system/.q-system/scripts/rearm-degraded-approvals.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/test/test-risk-seat-answer-stands.sh', 'q-system/.q-system/tests/test_carried_head.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_carried_head.py']
- disallowed_files: []
- run_step: on the jobs' copy, approved_head_from_record of a throwaway record with carried_head prints the carried head

### 2026-12-29T10:43:33Z
Reason: GitHub's test shard 6 was red: the clock register still named ROUND_RECORD_BEFORE, whose value this change takes from a function

Before:
- allowed_files: ['q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_carried_head.py.json', 'q-system/.q-system/scripts/approved_waits.py', 'q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/prepush-approved-head.py', 'q-system/.q-system/scripts/rearm-degraded-approvals.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/test/test-risk-seat-answer-stands.sh', 'q-system/.q-system/tests/test_carried_head.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_carried_head.py']
- disallowed_files: []
- run_step: on the jobs' copy, approved_head_from_record of a throwaway record with carried_head prints the carried head

After:
- allowed_files: ['q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_carried_head.py.json', 'q-system/.q-system/scripts/approved_waits.py', 'q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/prepush-approved-head.py', 'q-system/.q-system/scripts/rearm-degraded-approvals.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/test/test-risk-seat-answer-stands.sh', 'q-system/.q-system/tests/test_carried_head.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_carried_head.py']
- disallowed_files: []
- run_step: on the jobs' copy, approved_head_from_record of a throwaway record with carried_head prints the carried head

### 2026-12-29T10:50:43Z
Reason: round 2, second reader: carried_from is already cap-ladder.py's field for the predecessor PR; the new field is carried_head_of. Case G5d of test-review-chain.sh loads the library it needs

Before:
- allowed_files: ['q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_carried_head.py.json', 'q-system/.q-system/scripts/approved_waits.py', 'q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/prepush-approved-head.py', 'q-system/.q-system/scripts/rearm-degraded-approvals.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/test/test-risk-seat-answer-stands.sh', 'q-system/.q-system/tests/test_carried_head.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_carried_head.py']
- disallowed_files: []
- run_step: on the jobs' copy, approved_head_from_record of a throwaway record with carried_head prints the carried head

After:
- allowed_files: ['q-system/.q-system/scripts/test/test-review-chain.sh', 'q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_carried_head.py.json', 'q-system/.q-system/scripts/approved_waits.py', 'q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/prepush-approved-head.py', 'q-system/.q-system/scripts/rearm-degraded-approvals.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/test/test-risk-seat-answer-stands.sh', 'q-system/.q-system/tests/test_carried_head.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_carried_head.py']
- disallowed_files: []
- run_step: on the jobs' copy, approved_head_from_record of a throwaway record with carried_head prints the carried head
