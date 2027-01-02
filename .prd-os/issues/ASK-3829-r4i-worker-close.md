---
id: ASK-3829-r4i-worker-close
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/tests/fixtures/road_world.py
  - q-system/.q-system/tests/test_carried_head.py
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/test/test-worker-step0.sh
  - q-system/.q-system/scripts/test/test-repo-preflight.sh
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/terminal-states.json
  - q-system/.q-system/tests/test_road_three_runs.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json
  - q-system/.q-system/tests/test_worker_closes_order.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_road_three_runs.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json
  - q-system/.q-system/tests/test_worker_closes_order.py
run_step: "proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T11:46:15Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

With the road mode on, the fleet worker closes the PRD OS order of an approved PR in a tree of its own, pushes it, lets the reviewer carry the approval and only then arms auto merge. A machine fault costs nothing, a refused seal goes to a build round. report and off push nothing and arm as before. A later run of an approved PR finds its receipt on origin and pages nothing (sp-4d300ed6). test-worker-step0.sh starts no real bot.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: With the road mode on, the fleet worker closes the PRD OS order of an approved PR in a tree of its own, pushes it, lets the reviewer carry the approval and only then arms auto merge. A machine fault costs nothing, a refused seal goes to a build round. report and off push nothing and arm as before. A later run of an approved PR finds its receipt on origin and pages nothing (sp-4d300ed6). test-worker-step0.sh starts no real bot.
Readers: converge.sh and every gate through approved_head_from_record
Writers: prd_road.py seal in the worker's throwaway tree; the reviewer writes the carry
Callers: converge.sh, started by kipi-dispatch.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the worker without road_close; the on case and the hold cases have to go red. The scripts of PR 1839's head are red in both converge cases.
Live check: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T11:56:00Z
Reason: the worker reads an order's status with git cat-file in the target repo; the preflight test lists the verbs that only read

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/test_road_three_runs.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json', 'q-system/.q-system/tests/test_worker_closes_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_road_three_runs.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched

After:
- allowed_files: ['q-system/.q-system/scripts/test/test-repo-preflight.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/test_road_three_runs.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json', 'q-system/.q-system/tests/test_worker_closes_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_road_three_runs.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched

### 2026-12-29T11:58:49Z
Reason: the on case lives in test_approval_carry_writer.py, where the test world of PR 1901 put it

Before:
- allowed_files: ['q-system/.q-system/scripts/test/test-repo-preflight.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/test_road_three_runs.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json', 'q-system/.q-system/tests/test_worker_closes_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_road_three_runs.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched

After:
- allowed_files: ['q-system/.q-system/scripts/test/test-repo-preflight.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/test_approval_carry_writer.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json', 'q-system/.q-system/tests/test_worker_closes_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_approval_carry_writer.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched

### 2026-12-29T12:52:20Z
Reason: lead 2026-12-29: the false receipt page of the mode report (sp-4d300ed6) is repaired here; test-worker-step0.sh started real bot turns and gets stand-ins

Before:
- allowed_files: ['q-system/.q-system/scripts/test/test-repo-preflight.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/test_approval_carry_writer.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json', 'q-system/.q-system/tests/test_worker_closes_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_approval_carry_writer.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched

After:
- allowed_files: ['q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/test/test-worker-step0.sh', 'q-system/.q-system/scripts/test/test-repo-preflight.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/test_approval_carry_writer.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json', 'q-system/.q-system/tests/test_worker_closes_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_approval_carry_writer.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched

### 2026-12-29T13:04:19Z
Reason: test_carried_head.py lists every direct read of head_sha with its reason; converge.sh's receipt question is one

Before:
- allowed_files: ['q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/test/test-worker-step0.sh', 'q-system/.q-system/scripts/test/test-repo-preflight.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/test_approval_carry_writer.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json', 'q-system/.q-system/tests/test_worker_closes_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_approval_carry_writer.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched

After:
- allowed_files: ['q-system/.q-system/tests/test_carried_head.py', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/test/test-worker-step0.sh', 'q-system/.q-system/scripts/test/test-repo-preflight.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/test_approval_carry_writer.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json', 'q-system/.q-system/tests/test_worker_closes_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_approval_carry_writer.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched

### 2026-12-29T13:32:45Z
Reason: PR 1901 is on main: the case for both modes stays in its test_road_three_runs.py; the two repairs the lead added are named

Before:
- allowed_files: ['q-system/.q-system/tests/test_carried_head.py', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/test/test-worker-step0.sh', 'q-system/.q-system/scripts/test/test-repo-preflight.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/test_approval_carry_writer.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json', 'q-system/.q-system/tests/test_worker_closes_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_approval_carry_writer.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched

After:
- allowed_files: ['q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/tests/test_carried_head.py', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/test/test-worker-step0.sh', 'q-system/.q-system/scripts/test/test-repo-preflight.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/test_road_three_runs.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_closes_order.py.json', 'q-system/.q-system/tests/test_worker_closes_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py q-system/.q-system/tests/test_road_three_runs.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; on real tickets the default stays report until the mode is switched
