---
id: ASK-3829-r4d-seat
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/model_route.py
  - q-system/.q-system/scripts/test/test-worker-codex-commit-timeout.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-codex-commit-timeout.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "from the jobs' copy, with a scratch state folder, a refused Codex run leaves a row and the next codex-exec exits 77"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-28T22:50:43Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The worker's own Codex run reports how it ended to the one writer of seats-down.json, model_route.py seat result. A login that is out of quota is skipped by every caller for 30 minutes; a login that refuses its default model is skipped by the worker only; a run that answered opens the login again.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The worker's own Codex run reports how it ended to the one writer of seats-down.json, model_route.py seat result. A login that is out of quota is skipped by every caller for 30 minutes; a login that refuses its default model is skipped by the worker only; a run that answered opens the login again.
Readers: fleet-run.sh codex-exec, fleet-run.sh review and pr-review-agent.sh ask the memory before a call
Writers: model_route.py seat result, the one writer
Callers: linear-worker.sh second_seat_run
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: second_seat_run reports nothing, as on main today; the two dead-login cases have to go red.
Live check: from the jobs' copy, with a scratch state folder, a refused Codex run leaves a row and the next codex-exec exits 77

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-28T23:03:54Z
Reason: review of PR 1830: the store kept one row per login, so two refused models erased each other; the repair sits in model_route.py

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/fleet-run.sh', 'q-system/.q-system/scripts/test/test-worker-codex-commit-timeout.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-worker-codex-commit-timeout.sh']
- disallowed_files: []
- run_step: from the jobs' copy, with a scratch state folder, a refused Codex run leaves a row and the next codex-exec exits 77

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/fleet-run.sh', 'q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/test/test-worker-codex-commit-timeout.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-worker-codex-commit-timeout.sh']
- disallowed_files: []
- run_step: from the jobs' copy, with a scratch state folder, a refused Codex run leaves a row and the next codex-exec exits 77
