---
id: ASK-7973-start-after-run
title: A start that meets a running job is not lost
status: closed
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - q-system/.q-system/scripts/start_after_run.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/tests/test_start_after_run.py
  - .prd-os/issues/ASK-7973-start-at-refusal.md
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/linear-worker.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_start_after_run.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/start_after_run.py
  - q-system/.q-system/tests/test_start_after_run.py
run_step: "grep -E 'com.kipi.(dispatch|cap-ladder)' \"$HOME/.local/state/kipi/start-after-run/log\" | tail -5 | grep ."
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-24T16:58:46Z -->

# A start that meets a running job is not lost

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

A start that meets a running job is not lost. 1. The reviewer's two starts, the dispatcher at a refusal and the cap ladder at the round cap, go through start_after_run.py: an idle job starts now, a running one as soon as that run has ended. 2. If another run began by itself in between, nothing is started; several requests during one run lead to one start. 3. The caller goes on at once, and the waiting part outlives it. 4. A test never starts a live job. It corrects the order ASK-7973-start-at-refusal, which said launchd starts a running job again when it ends: launchd drops that start and answers 0.

## Work order

Outcome: A start that meets a running job is not lost. 1. The reviewer's two starts, the dispatcher at a refusal and the cap ladder at the round cap, go through start_after_run.py: an idle job starts now, a running one as soon as that run has ended. 2. If another run began by itself in between, nothing is started; several requests during one run lead to one start. 3. The caller goes on at once, and the waiting part outlives it. 4. A test never starts a live job. It corrects the order ASK-7973-start-at-refusal, which said launchd starts a running job again when it ends: launchd drops that start and answers 0.
Readers: com.kipi.dispatch and com.kipi.cap-ladder, which are started; the log ~/.local/state/kipi/start-after-run/log is read by the live check
Writers: start_after_run.py alone writes ~/.local/state/kipi/start-after-run
Callers: kick_dispatcher and kick_cap_ladder in pr-review-agent.sh; kick() in ladder_steps.py on sana/ask-7786-side-by-side takes it too
Copies: the two launchctl kickstart calls in pr-review-agent.sh are replaced; no other script of the reviewer starts a job
Deliberate break: Each of these must turn test_start_after_run.py red: a running job is started without waiting; a newer run is started over; two requests during one run start two; a HOME that is not the account's starts a job.
Live check: grep -E 'com.kipi.(dispatch|cap-ladder)' "$HOME/.local/state/kipi/start-after-run/log" | tail -5 | grep .

## Deliverables

<!-- Check each box when it ships. -->
- [x] A start that meets a running job is not lost

## Amendments

### 2026-12-24T17:45:55Z
Reason: Three wrong sentences the readers of 1684 and 1689 named are corrected in this change: two hints in issue_runner.py, one log line each in linear-worker.sh and converge.sh

Before:
- allowed_files: ['q-system/.q-system/scripts/start_after_run.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/tests/test_start_after_run.py', '.prd-os/issues/ASK-7973-start-at-refusal.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_start_after_run.py']
- disallowed_files: []
- run_step: grep -E 'com.kipi.(dispatch|cap-ladder)' "$HOME/.local/state/kipi/start-after-run/log" | tail -5 | grep .

After:
- allowed_files: ['q-system/.q-system/scripts/start_after_run.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/tests/test_start_after_run.py', '.prd-os/issues/ASK-7973-start-at-refusal.md', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/linear-worker.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_start_after_run.py']
- disallowed_files: []
- run_step: grep -E 'com.kipi.(dispatch|cap-ladder)' "$HOME/.local/state/kipi/start-after-run/log" | tail -5 | grep .

### 2026-12-24T18:33:57Z
Reason: Second read of 1702: started is said only when the run counter went up; 1684's closing record left the branch

Before:
- allowed_files: ['q-system/.q-system/scripts/start_after_run.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/tests/test_start_after_run.py', '.prd-os/issues/ASK-7973-start-at-refusal.md', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/linear-worker.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_start_after_run.py']
- disallowed_files: []
- run_step: grep -E 'com.kipi.(dispatch|cap-ladder)' "$HOME/.local/state/kipi/start-after-run/log" | tail -5 | grep .

After:
- allowed_files: ['q-system/.q-system/scripts/start_after_run.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/tests/test_start_after_run.py', '.prd-os/issues/ASK-7973-start-at-refusal.md', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/linear-worker.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_start_after_run.py']
- disallowed_files: []
- run_step: grep -E 'com.kipi.(dispatch|cap-ladder)' "$HOME/.local/state/kipi/start-after-run/log" | tail -5 | grep .
