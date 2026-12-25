---
id: ASK-7973-reader-command-limit
title: No command of a reviewer eats the read
status: closed
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - q-system/.q-system/scripts/review-command-limit.py
  - q-system/.q-system/tests/test_review_command_limit.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/test-review-late-verdict.sh
  - q-system/.q-system/tests/test_review_ci_state.py
  - q-system/.q-system/tests/test_review_lean.py
  - q-system/.q-system/hold-label-consumers.json
  - q-system/output/rca/rca-reader-time-goes-into-own-commands-2026-12-24.md
  - q-system/output/rca/rca-ask7973-pr1735-three-rounds-2026-12-24.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_review_command_limit.py
  - bash q-system/.q-system/scripts/test/test-review-late-verdict.sh
  - python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/review-command-limit.py
  - q-system/.q-system/tests/test_review_command_limit.py
  - q-system/output/rca/rca-reader-time-goes-into-own-commands-2026-12-24.md
run_step: "grep -rhE --include='*.log' 'review-command-limit: ended a command of the reviewer after' \"$HOME/.local/state/kipi\" | tail -3 | grep ."
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-24T22:18:19Z -->

# No command of a reviewer eats the read

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

No single command of a reviewer runs longer than 180 seconds. 1. review-command-limit.py runs next to each reviewer, ends the outermost command that is over the limit with everything below it, says so in the review log, and ends with the read. 2. The reader itself, its helpers, a young command and other sessions are left alone, and the read goes on to its verdict. 3. The order of the read says an ended command is no finding. 4. The sentence about ci-tests.txt stands in the order only when that file has rows.

## Work order

Outcome: No single command of a reviewer runs longer than 180 seconds. 1. review-command-limit.py runs next to each reviewer, ends the outermost command that is over the limit with everything below it, says so in the review log, and ends with the read. 2. The reader itself, its helpers, a young command and other sessions are left alone, and the read goes on to its verdict. 3. The order of the read says an ended command is no finding. 4. The sentence about ci-tests.txt stands in the order only when that file has rows.
Readers: the reviewer (Claude or Codex) sees its command end; whoever reads the review log sees the line that says so
Writers: review-command-limit.py writes one line per ended command to the review log, nothing else
Callers: run_bounded in pr-review-agent.sh, once per read
Copies: COMMAND_SECONDS in bedrock_review.py is the same limit for Kimi, whose commands that script runs itself; it stays
Deliberate break: Each of these must turn a check red: a lone command whose shell is gone is missed (test_review_command_limit.py); run_bounded does not start the limit (test-review-late-verdict.sh); a process in the run's own group counts as a command (test_review_command_limit.py); only the shell is ended and its children live on (test_review_command_limit.py).
Live check: grep -rhE --include='*.log' 'review-command-limit: ended a command of the reviewer after' "$HOME/.local/state/kipi" | tail -3 | grep .

## Deliverables

<!-- Check each box when it ships. -->
- [x] No command of a reviewer eats the read

## Amendments

### 2026-12-24T22:47:02Z
Reason: First read: a lone command replaces its shell and was missed; the selector counts it now

Before:
- allowed_files: ['q-system/.q-system/scripts/review-command-limit.py', 'q-system/.q-system/tests/test_review_command_limit.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'q-system/.q-system/tests/test_review_ci_state.py', 'q-system/.q-system/tests/test_review_lean.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/output/rca/rca-reader-time-goes-into-own-commands-2026-12-24.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_review_command_limit.py', 'bash q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py']
- disallowed_files: []
- run_step: grep -rhE --include='*.log' 'review-command-limit: ended a command of the reviewer after' "$HOME/.local/state/kipi" | tail -3 | grep .

After:
- allowed_files: ['q-system/.q-system/scripts/review-command-limit.py', 'q-system/.q-system/tests/test_review_command_limit.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'q-system/.q-system/tests/test_review_ci_state.py', 'q-system/.q-system/tests/test_review_lean.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/output/rca/rca-reader-time-goes-into-own-commands-2026-12-24.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_review_command_limit.py', 'bash q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py']
- disallowed_files: []
- run_step: grep -rhE --include='*.log' 'review-command-limit: ended a command of the reviewer after' "$HOME/.local/state/kipi" | tail -3 | grep .

### 2026-12-24T23:33:08Z
Reason: Second read: a lone command in the first minute was missed; the selector takes every leader below the reader now

Before:
- allowed_files: ['q-system/.q-system/scripts/review-command-limit.py', 'q-system/.q-system/tests/test_review_command_limit.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'q-system/.q-system/tests/test_review_ci_state.py', 'q-system/.q-system/tests/test_review_lean.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/output/rca/rca-reader-time-goes-into-own-commands-2026-12-24.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_review_command_limit.py', 'bash q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py']
- disallowed_files: []
- run_step: grep -rhE --include='*.log' 'review-command-limit: ended a command of the reviewer after' "$HOME/.local/state/kipi" | tail -3 | grep .

After:
- allowed_files: ['q-system/.q-system/scripts/review-command-limit.py', 'q-system/.q-system/tests/test_review_command_limit.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'q-system/.q-system/tests/test_review_ci_state.py', 'q-system/.q-system/tests/test_review_lean.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/output/rca/rca-reader-time-goes-into-own-commands-2026-12-24.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_review_command_limit.py', 'bash q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py']
- disallowed_files: []
- run_step: grep -rhE --include='*.log' 'review-command-limit: ended a command of the reviewer after' "$HOME/.local/state/kipi" | tail -3 | grep .

### 2026-12-24T23:54:16Z
Reason: the RCA of the three refusals is part of the change

Before:
- allowed_files: ['q-system/.q-system/scripts/review-command-limit.py', 'q-system/.q-system/tests/test_review_command_limit.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'q-system/.q-system/tests/test_review_ci_state.py', 'q-system/.q-system/tests/test_review_lean.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/output/rca/rca-reader-time-goes-into-own-commands-2026-12-24.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_review_command_limit.py', 'bash q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py']
- disallowed_files: []
- run_step: grep -rhE --include='*.log' 'review-command-limit: ended a command of the reviewer after' "$HOME/.local/state/kipi" | tail -3 | grep .

After:
- allowed_files: ['q-system/.q-system/scripts/review-command-limit.py', 'q-system/.q-system/tests/test_review_command_limit.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'q-system/.q-system/tests/test_review_ci_state.py', 'q-system/.q-system/tests/test_review_lean.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/output/rca/rca-reader-time-goes-into-own-commands-2026-12-24.md', 'q-system/output/rca/rca-ask7973-pr1735-three-rounds-2026-12-24.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_review_command_limit.py', 'bash q-system/.q-system/scripts/test/test-review-late-verdict.sh', 'python3 -m pytest -q q-system/.q-system/tests/test_review_ci_state.py']
- disallowed_files: []
- run_step: grep -rhE --include='*.log' 'review-command-limit: ended a command of the reviewer after' "$HOME/.local/state/kipi" | tail -3 | grep .
