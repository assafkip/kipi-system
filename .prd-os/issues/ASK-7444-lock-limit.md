---
id: ASK-7444-lock-limit
title: Dispatcher starts more than one run per repo when linear-lanes.sh capacity allows
status: closed
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - q-system/.q-system/scripts/verify-throttle.sh
  - q-system/.q-system/verify.sh
  - q-system/.q-system/scripts/test/test-verify-throttle.sh
  - q-system/.q-system/tests/test_tests_on_github.py
  - q-system/.q-system/scripts/pr_verify.py
  - q-system/.q-system/scripts/test_pr_verify.py
  - q-system/output/rca/rca-ask7444-commit-line-three-rounds-2026-12-23.md
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-verify-throttle.sh
  - python3 q-system/.q-system/scripts/test_pr_verify.py
  - python3 -m pytest -q q-system/.q-system/tests/test_tests_on_github.py -k ended_by_the_clock
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-verify-throttle.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T12:05:15Z -->

# Dispatcher starts more than one run per repo when linear-lanes.sh capacity allows

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

## Acceptance

A commit that waits for the machine lock is never refused for waiting. A run that holds the lock for more than 45 minutes while somebody waits is ended by the one that waits, with everything it left behind that still has the lock, and its own caller reads that nothing was checked. A check that was red before that stays a red.

## Work order

Outcome: A commit that waits for the machine lock is never refused for waiting. A run that holds the lock for more than 45 minutes while somebody waits is ended by the one that waits, with everything it left behind that still has the lock, and its own caller reads that nothing was checked. A check that was red before that stays a red.
Readers: verify.sh reads verify-ended.log beside the lock when a check or the run fails, auto-commit.py reads the verify.sh: COLLISION marker as transient
Writers: verify-throttle.sh is the only writer of verify-ended.log and of verify.flock
Callers: verify.sh starts verify-throttle.sh for each run outside CI that has whole suites to run on this machine, pr_verify.py starts verify.sh --full and writes no receipt when it exits 75
Copies: kipi update carries the scripts into each instance, and older copies share the same lock
Deliberate break: without-the-change: with the script from before this change the waiter in case 14 of test-verify-throttle.sh never gets the lock from the leftover
Live check: bash q-system/.q-system/scripts/test/test-verify-throttle.sh

## Deliverables

<!-- Check each box when it ships. -->
- [x] The waiter ends a run that holds the machine lock past its limit, and the ended run says nothing was checked

## Amendments

### 2026-12-24T13:18:25Z
Reason: the runner refused five passes of the whole file (431 s a pass): the check runs the cases this issue added, and GitHub ran the whole file green on 0190fcb68

Before:
- allowed_files: ['q-system/.q-system/scripts/verify-throttle.sh', 'q-system/.q-system/verify.sh', 'q-system/.q-system/scripts/test/test-verify-throttle.sh', 'q-system/.q-system/tests/test_tests_on_github.py', 'q-system/.q-system/scripts/pr_verify.py', 'q-system/.q-system/scripts/test_pr_verify.py', 'q-system/output/rca/rca-ask7444-commit-line-three-rounds-2026-12-23.md']
- required_checks: ['bash q-system/.q-system/scripts/test/test-verify-throttle.sh', 'python3 q-system/.q-system/scripts/test_pr_verify.py', 'python3 -m pytest -q q-system/.q-system/tests/test_tests_on_github.py']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-verify-throttle.sh

After:
- allowed_files: ['q-system/.q-system/scripts/verify-throttle.sh', 'q-system/.q-system/verify.sh', 'q-system/.q-system/scripts/test/test-verify-throttle.sh', 'q-system/.q-system/tests/test_tests_on_github.py', 'q-system/.q-system/scripts/pr_verify.py', 'q-system/.q-system/scripts/test_pr_verify.py', 'q-system/output/rca/rca-ask7444-commit-line-three-rounds-2026-12-23.md']
- required_checks: ['bash q-system/.q-system/scripts/test/test-verify-throttle.sh', 'python3 q-system/.q-system/scripts/test_pr_verify.py', 'python3 -m pytest -q q-system/.q-system/tests/test_tests_on_github.py -k ended_by_the_clock']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-verify-throttle.sh
