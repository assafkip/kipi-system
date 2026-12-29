---
id: ASK-3829-r4h2-writer
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_approval_carry_writer.py.json
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - q-system/.q-system/tests/test_approval_carry_writer.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_approval_carry_writer.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_approval_carry_writer.py.json
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - q-system/.q-system/tests/test_approval_carry_writer.py
run_step: "on the jobs' copy, the next carried PR's verdict record names its live head in carried_head"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T10:31:55Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The reviewer's carry of an approval over a clean order close writes into the verdict record which head the approval now stands on (carried_head), with the head it came from beside it (carried_head_of), once GitHub took the status. head_sha, the round and the time stay those of the read. The real converge.sh ends at a carried head and still stops at a push after it.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The reviewer's carry of an approval over a clean order close writes into the verdict record which head the approval now stands on (carried_head), with the head it came from beside it (carried_head_of), once GitHub took the status. head_sha, the round and the time stay those of the read. The real converge.sh ends at a carried head and still stops at a push after it.
Readers: every gate through approval_head in approved_waits.py (PR 1893)
Writers: post_reviewer_status in pr-review-agent.sh, for a carry only
Callers: the reviewer run by linear-worker.sh, cap-ladder.py, pr-owner.py and by hand
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the carry writes nothing into the record; the posted carry and the converge case have to go red.
Live check: on the jobs' copy, the next carried PR's verdict record names its live head in carried_head

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T10:43:37Z
Reason: converge.sh is a second writer of the carry: it moves the head with its own receipt and carries the approval. Both writers now call one function in pr-verdict-lib.sh

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_approval_carry_writer.py.json', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/tests/test_approval_carry_writer.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_approval_carry_writer.py']
- disallowed_files: []
- run_step: on the jobs' copy, the next carried PR's verdict record names its live head in carried_head

After:
- allowed_files: ['q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_approval_carry_writer.py.json', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/tests/test_approval_carry_writer.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_approval_carry_writer.py']
- disallowed_files: []
- run_step: on the jobs' copy, the next carried PR's verdict record names its live head in carried_head

### 2026-12-29T10:56:03Z
Reason: the field is carried_head_of: carried_from is cap-ladder.py's

Before:
- allowed_files: ['q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_approval_carry_writer.py.json', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/tests/test_approval_carry_writer.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_approval_carry_writer.py']
- disallowed_files: []
- run_step: on the jobs' copy, the next carried PR's verdict record names its live head in carried_head

After:
- allowed_files: ['q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_approval_carry_writer.py.json', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/tests/test_approval_carry_writer.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_approval_carry_writer.py']
- disallowed_files: []
- run_step: on the jobs' copy, the next carried PR's verdict record names its live head in carried_head
