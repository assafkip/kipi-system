---
id: ASK-3829-wait-door
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/wait-guard.sh
  - plugins/kipi-core/hooks/background-job-stop-gate.py
  - plugins/kipi-core/.claude-plugin/plugin.json
  - q-system/.q-system/tests/test_wait_has_consumer.py
  - q-system/.q-system/tests/test_background_job_stop_gate.py
  - gates/subagent-bg-wait-guard/subagent_bg_wait_guard.py
disallowed_files: []
required_checks:
  - python3 -m pytest q-system/.q-system/tests/test_wait_has_consumer.py -q
  - python3 -m pytest q-system/.q-system/tests/test_background_job_stop_gate.py -q
required_reviews: []
work_order: stated
run_step: "after the merge, one real session starts a job through the live wait-guard.sh with a next step, ends while the job runs, and the next step runs after it; the same session with a plain background job is held"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "On main at 0b79b4be1 wait-guard.sh starts no job: the 10 new cases of test_wait_has_consumer.py fail there, and the stop gate tells every agent to wait for its job."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T01:25:48Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An agent may end while a job of its own runs, when a named script takes the next step. wait-guard.sh takes a job after `--`: it starts the job in a session of its own and returns at once, when wait-has-consumer.py names who acts on the ref, or when --then names a script on disk that goes on with the job's exit code and log. Otherwise nothing starts. background-job-stop-gate.py still holds an agent with an unowned job, and its message names this door. Proven by the tests test_wait_has_consumer.py and test_background_job_stop_gate.py. Step S6. Builder: Kimi through fleet-run.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An agent may end while a job of its own runs, when a named script takes the next step. wait-guard.sh takes a job after `--`: it starts the job in a session of its own and returns at once, when wait-has-consumer.py names who acts on the ref, or when --then names a script on disk that goes on with the job's exit code and log. Otherwise nothing starts. background-job-stop-gate.py still holds an agent with an unowned job, and its message names this door. Proven by the tests test_wait_has_consumer.py and test_background_job_stop_gate.py. Step S6. Builder: Kimi through fleet-run.sh.
Readers: searched background, wait, consumer, next step, detached, start_new_session, then code_ask.py by what it does; found wait-guard.sh and wait-has-consumer.py (say whether something acts, start nothing), background-job-stop-gate.py and subagent_bg_wait_guard.py (hold an agent for its job), start_after_run.py (launchd jobs only); missing: a door that starts the job and hands the next step to a script
Writers: wait-guard.sh is the one writer of its job logs under the kipi state folder
Callers: every agent that the stop gate holds reads the door in the gate's message; step S7 names it in its refusal
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; the kipi-core plugin copy, moved by its version
Deliberate break: the check that --then names a script on disk, a branch of wait-guard.sh proven by the script test_wait_has_consumer.py, is taken out: a job starts with nothing after it
Live check: after the merge, one real session starts a job through the live wait-guard.sh with a next step, ends while the job runs, and the next step runs after it; the same session with a plain background job is held

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T01:38:41Z
Reason: review round 1: the second stop gate's text names the door too

Before:
- allowed_files: ['q-system/.q-system/scripts/wait-guard.sh', 'plugins/kipi-core/hooks/background-job-stop-gate.py', 'plugins/kipi-core/.claude-plugin/plugin.json', 'q-system/.q-system/tests/test_wait_has_consumer.py', 'q-system/.q-system/tests/test_background_job_stop_gate.py']
- required_checks: ['python3 -m pytest q-system/.q-system/tests/test_wait_has_consumer.py -q', 'python3 -m pytest q-system/.q-system/tests/test_background_job_stop_gate.py -q']
- disallowed_files: []
- run_step: after the merge, one real session starts a job through the live wait-guard.sh with a next step, ends while the job runs, and the next step runs after it; the same session with a plain background job is held

After:
- allowed_files: ['q-system/.q-system/scripts/wait-guard.sh', 'plugins/kipi-core/hooks/background-job-stop-gate.py', 'plugins/kipi-core/.claude-plugin/plugin.json', 'q-system/.q-system/tests/test_wait_has_consumer.py', 'q-system/.q-system/tests/test_background_job_stop_gate.py', 'gates/subagent-bg-wait-guard/subagent_bg_wait_guard.py']
- required_checks: ['python3 -m pytest q-system/.q-system/tests/test_wait_has_consumer.py -q', 'python3 -m pytest q-system/.q-system/tests/test_background_job_stop_gate.py -q']
- disallowed_files: []
- run_step: after the merge, one real session starts a job through the live wait-guard.sh with a next step, ends while the job runs, and the next step runs after it; the same session with a plain background job is held
