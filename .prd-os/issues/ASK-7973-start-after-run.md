---
id: ASK-7973-start-after-run
title: A start that meets a running job is not lost
status: in-progress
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
- [ ] A start that meets a running job is not lost
