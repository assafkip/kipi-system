---
id: ASK-7973-read-ends-with-answer
title: A read of a change ends with an answer
status: closed
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - q-system/.q-system/scripts/review-ci-state.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/tests/test_review_ci_state.py
  - q-system/.q-system/tests/test_review_lean.py
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/scripts/test/test-review-late-verdict.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-late-verdict.sh.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py
  - bash q-system/.q-system/scripts/test/test-review-late-verdict.sh
  - python3 -m pytest -q q-system/.q-system/tests/test_review_lean.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/review-ci-state.py
  - q-system/.q-system/tests/test_review_ci_state.py
  - q-system/.q-system/scripts/test/test-review-late-verdict.sh
run_step: "grep -rhE --include='*.log' 'tests on GitHub: State: (green|running|red)' \"$HOME/.local/state/kipi/risk-second-seat\" | tail -3 | grep ."
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-24T18:47:22Z -->

# A read of a change ends with an answer

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

A read of a change ends with an answer. 1. The second reader of a high-risk change does not run a test again that GitHub ran on the same commit: before its order is written, review-ci-state.py asks GitHub by commit and gives the state and, for each test file of the change, the result and seconds; the order says to run only what GitHub cannot, and to judge a time limit on GitHub's seconds. 2. Without an answer from GitHub that order is today's, word for word, and the first reader's order does not change at all, so each pair of reads shows whether the new text finds less. 3. A Claude read that runs into its time limit is asked once, in its own session and for at most 300 seconds, for its verdict. It names each changed file it did not read; an approval that names one, or leaves that line out, is not taken. The words and the check are those of bedrock_review.py limit.

## Work order

Outcome: A read of a change ends with an answer. 1. The second reader of a high-risk change does not run a test again that GitHub ran on the same commit: before its order is written, review-ci-state.py asks GitHub by commit and gives the state and, for each test file of the change, the result and seconds; the order says to run only what GitHub cannot, and to judge a time limit on GitHub's seconds. 2. Without an answer from GitHub that order is today's, word for word, and the first reader's order does not change at all, so each pair of reads shows whether the new text finds less. 3. A Claude read that runs into its time limit is asked once, in its own session and for at most 300 seconds, for its verdict. It names each changed file it did not read; an approval that names one, or leaves that line out, is not taken. The words and the check are those of bedrock_review.py limit.
Readers: the second reader (Codex, Kimi or Opus) reads the text in its order and ci-tests.txt in its context folder, the verdict record is written from the late answer as from any review
Writers: review-ci-state.py alone writes ci-tests.txt
Callers: pr-review-agent.sh, once per review whose status is not kipi/reviewer-approved, run_engine in pr-review-agent.sh calls late_verdict after a claude read that used up its time
Copies: light_ci_state in pr-review-agent.sh asks whether all checks passed, to approve a tiny change; it names no test and stays as it is, the text and the check for a cut read stay in bedrock_review.py, which asks Kimi the same; nothing is copied
Deliberate break: Each of these must turn test_review_ci_state.py red: the first reader gets the new text; no answer from GitHub counts as an answer; the state of another commit counts; a running check reads as green; the delta round keeps the old rule beside the new one. Each of these must turn test-review-late-verdict.sh red: an approval that names an unread file is taken; an approval without the line is taken; a read that failed early is asked; another session is asked.
Live check: grep -rhE --include='*.log' 'tests on GitHub: State: (green|running|red)' "$HOME/.local/state/kipi/risk-second-seat" | tail -3 | grep .

## Deliverables

<!-- Check each box when it ships. -->
- [x] A read of a change ends with an answer

## Amendments

### 2026-12-24T19:17:01Z
Reason: a time limit is judged on GitHub's seconds: the second read of PR 1508 ended a second time without a verdict after timing one file eight times

Before:
- allowed_files: ['q-system/.q-system/scripts/review-ci-state.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/tests/test_review_ci_state.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-late-verdict.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py', 'bash q-system/.q-system/scripts/test/test-review-late-verdict.sh']
- disallowed_files: []
- run_step: grep -rhE --include='*.log' 'tests on GitHub: State: (green|running|red)' "$HOME/.local/state/kipi/risk-second-seat" | tail -3 | grep .

After:
- allowed_files: ['q-system/.q-system/scripts/review-ci-state.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/tests/test_review_ci_state.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-late-verdict.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py', 'bash q-system/.q-system/scripts/test/test-review-late-verdict.sh']
- disallowed_files: []
- run_step: grep -rhE --include='*.log' 'tests on GitHub: State: (green|running|red)' "$HOME/.local/state/kipi/risk-second-seat" | tail -3 | grep .

### 2026-12-24T20:30:57Z
Reason: test_review_lean.py pins the reviewer's Claude line; this change adds a second one, so the test is part of it and is a required check

Before:
- allowed_files: ['q-system/.q-system/scripts/review-ci-state.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/tests/test_review_ci_state.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-late-verdict.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py', 'bash q-system/.q-system/scripts/test/test-review-late-verdict.sh']
- disallowed_files: []
- run_step: grep -rhE --include='*.log' 'tests on GitHub: State: (green|running|red)' "$HOME/.local/state/kipi/risk-second-seat" | tail -3 | grep .

After:
- allowed_files: ['q-system/.q-system/scripts/review-ci-state.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/tests/test_review_ci_state.py', 'q-system/.q-system/tests/test_review_lean.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-late-verdict.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py', 'bash q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'python3 -m pytest -q q-system/.q-system/tests/test_review_lean.py']
- disallowed_files: []
- run_step: grep -rhE --include='*.log' 'tests on GitHub: State: (green|running|red)' "$HOME/.local/state/kipi/risk-second-seat" | tail -3 | grep .
