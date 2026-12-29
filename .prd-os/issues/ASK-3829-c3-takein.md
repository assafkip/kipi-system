---
id: ASK-3829-c3-takein
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - q-system/.q-system/scripts/stall-check.py
  - q-system/.q-system/scripts/stall-sweep.py
  - q-system/.q-system/scripts/wait-has-consumer.py
  - q-system/.q-system/tests/test_stall_check.py
  - q-system/.q-system/tests/test_stall_sweep_dispatch_pause.py
  - q-system/.q-system/tests/test_wait_has_consumer.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_stall_check.py q-system/.q-system/tests/test_stall_sweep_dispatch_pause.py q-system/.q-system/tests/test_wait_has_consumer.py
required_reviews: []
work_order: stated
new_files: []
run_step: "a dry run on the real fleet prints 'ready assafkip/kipi-system#1090' and ends 0"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T08:54:57Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The hourly pr-owner run ends 0 when it did its work. 1. An approved pull request whose PRD OS order is still open is held by the merge gate. pr-owner says who closes the order, tells Sana once, counts it apart and does not end with 2 for it. Every other refusal is still a failure. 2. A paused project costs nothing, asked with the repository's name so that the home project counts too: one line names each open pull request as ready, and there is no write, no model call and no record. The first run after the pause file goes works them.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The hourly pr-owner run ends 0 when it did its work. 1. An approved pull request whose PRD OS order is still open is held by the merge gate. pr-owner says who closes the order, tells Sana once, counts it apart and does not end with 2 for it. Every other refusal is still a failure. 2. A paused project costs nothing, asked with the repository's name so that the home project counts too: one line names each open pull request as ready, and there is no write, no model call and no record. The first run after the pause file goes works them.
Readers: launchd-health-check.py reads the exit code of com.kipi.pr-owner, people read ~/.config/kipi/pr-owner.log
Writers: pr-owner.py writes ~/.local/state/kipi/pr-owner/state.json
Callers: com.kipi.pr-owner.plist runs pr-owner.py --apply every hour, cap-ladder.py calls pause_file()
Copies: ~/.local/state/kipi/jobs/com.kipi.pr-owner/kipi-system, moved by kipi-job-pinned.sh
Deliberate break: pause_file is asked without the slug again; the case with the pause file in the dispatch copy has to go red.
Live check: a dry run on the real fleet prints 'ready assafkip/kipi-system#1090' and ends 0

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T09:13:36Z
Reason: Review round 1 of PR 1886: the contract test holds the written promises of pr-owner, and three scripts name pr-owner as the mover of PRs in a paused project

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py']
- disallowed_files: []
- run_step: a dry run on the real fleet prints 'ready assafkip/kipi-system#1090' and ends 0

After:
- allowed_files: ['q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'q-system/.q-system/scripts/stall-check.py', 'q-system/.q-system/scripts/stall-sweep.py', 'q-system/.q-system/scripts/wait-has-consumer.py', 'q-system/.q-system/tests/test_stall_check.py', 'q-system/.q-system/tests/test_stall_sweep_dispatch_pause.py', 'q-system/.q-system/tests/test_wait_has_consumer.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-pr-owner.py', 'python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_stall_check.py q-system/.q-system/tests/test_stall_sweep_dispatch_pause.py q-system/.q-system/tests/test_wait_has_consumer.py']
- disallowed_files: []
- run_step: a dry run on the real fleet prints 'ready assafkip/kipi-system#1090' and ends 0
