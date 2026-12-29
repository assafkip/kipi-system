---
id: ASK-3829-r4l-answers
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/issue_findings.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - q-system/.q-system/terminal-states.json
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - q-system/.q-system/tests/fixtures/road_world.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_answers_findings.py.json
  - q-system/.q-system/tests/test_worker_answers_findings.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_answers_findings.py
required_reviews: []
work_order: stated
run_step: "proof.sh runs four made-up tickets on main in the mode on; its repair ticket needs an answer on main"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T15:20:38Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A worker PR that was refused and repaired closes: the repair run reads the refusal's findings into the order, the builder answers each one, and the answers are committed before the next review starts. A finding left out gets one more try and then holds the PR with its name. No script writes an answer.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A worker PR that was refused and repaired closes: the repair run reads the refusal's findings into the order, the builder answers each one, and the answers are committed before the next review starts. A finding left out gets one more try and then holds the PR with its name. No script writes an answer.
Readers: prd_road.py findings, asked by linear-worker.sh; close and seal read the same answers file
Writers: issue_findings.py set-disposition, run by the builder; issue_runner.py import-review
Callers: linear-worker.sh, started by kipi-dispatch.sh and converge.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the scripts as they are on main: a PR refused once never closes
Live check: proof.sh runs four made-up tickets on main in the mode on; its repair ticket needs an answer on main

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T16:22:20Z
Reason: The new test runs longer than the 60 seconds GitHub gives a test that names no limit of its own

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'plugins/kipi-dsse/scripts/prd_road.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/tests/test_worker_answers_findings.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_answers_findings.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; its repair ticket needs an answer on main

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'plugins/kipi-dsse/scripts/prd_road.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_answers_findings.py.json', 'q-system/.q-system/tests/test_worker_answers_findings.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_answers_findings.py']
- disallowed_files: []
- run_step: proof.sh runs four made-up tickets on main in the mode on; its repair ticket needs an answer on main
