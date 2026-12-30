---
id: ASK-3829-approved-ends
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/tests/test_worker_last_verdict.py
  - q-system/.q-system/tests/fixtures/road_world.py
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/test_import_review.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py
required_reviews: []
work_order: stated
run_step: "the cases order_fails_once, order_fails, dead_then_ok, dead_then_refuse and noans_fourth rerun on main"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T03:48:44Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A pull request that looks approved while its order or its second reader says no always gets a next step: when the order's own check fails at an approved head, road_seal_push keeps that refusal, so the run builds and charges one attempt and cap-ladder.py takes it at the cap; when the second reader took the approval back without a verdict, the first reader's old text is no verdict any more. Builder: Sana, by hand, a few lines of worker code.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A pull request that looks approved while its order or its second reader says no always gets a next step: when the order's own check fails at an approved head, road_seal_push keeps that refusal, so the run builds and charges one attempt and cap-ladder.py takes it at the cap; when the second reader took the approval back without a verdict, the first reader's old text is no verdict any more. Builder: Sana, by hand, a few lines of worker code.
Readers: searched road_call, road_seal_push, ROAD_RC, then demoted_at, extract_verdict, review_mds_newest_first; found road_close with its two callers, which already build and charge on exit 3, and three copies of the fallback to the old review text; missing: the refusal of verify was overwritten by the seal after it, and no copy asked for demoted_at
Writers: risk_demote in review-risk-lib.sh writes demoted_at, cap-ladder.py takes it away when it restores the approval; prd_road.py makes the exit codes
Callers: linear-worker.sh, started by kipi-dispatch.sh and converge.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: road_seal_push asks the seal again after a refused verify, as before: no build and no charge
Live check: the cases order_fails_once, order_fails, dead_then_ok, dead_then_refuse and noans_fourth rerun on main

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T04:02:57Z
Reason: a refusal posted again without its link got no build (PR 1934): the importer is where it is read

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/tests/fixtures/road_world.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py']
- disallowed_files: []
- run_step: the cases order_fails_once, order_fails, dead_then_ok, dead_then_refuse and noans_fourth rerun on main

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/tests/fixtures/road_world.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py']
- disallowed_files: []
- run_step: the cases order_fails_once, order_fails, dead_then_ok, dead_then_refuse and noans_fourth rerun on main

### 2026-12-30T04:28:04Z
Reason: the stand-in GitHub lost a post or read a half-written file when two calls met; it now takes one at a time

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/tests/fixtures/road_world.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py']
- disallowed_files: []
- run_step: the cases order_fails_once, order_fails, dead_then_ok, dead_then_refuse and noans_fourth rerun on main

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py']
- disallowed_files: []
- run_step: the cases order_fails_once, order_fails, dead_then_ok, dead_then_refuse and noans_fourth rerun on main

### 2026-12-30T04:36:39Z
Reason: the import tests copied a repo while git's background maintenance ran in it (CI red on this PR)

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py']
- disallowed_files: []
- run_step: the cases order_fails_once, order_fails, dead_then_ok, dead_then_refuse and noans_fourth rerun on main

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_last_verdict.py']
- disallowed_files: []
- run_step: the cases order_fails_once, order_fails, dead_then_ok, dead_then_refuse and noans_fourth rerun on main
