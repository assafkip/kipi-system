---
id: ASK-8014-second
title: validate stops downloading font packages from a slow Ubuntu mirror (4 of 25 runs lost 2 to 6 minutes)
status: closed
priority: p1
parent_prd: linear:ASK-8014
allowed_files:
  - q-system/.q-system/tests/test_worker_conflict_round.py
  - q-system/.q-system/tests/test_worker_push_refused.py
  - q-system/.q-system/tests/test_worker_last_verdict.py
  - q-system/.q-system/scripts/gate_parts.py
  - q-system/.q-system/scripts/test_gate_parts.py
  - q-system/.q-system/scripts/test_change_size.py
  - q-system/.q-system/test-seconds.json
  - .github/workflows/validate.yml
  - q-system/.q-system/tests/test_worker_conflict_unsolved.py
  - q-system/.q-system/tests/test_worker_push_told.py
  - q-system/.q-system/tests/test_worker_last_verdict_repairs.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_conflict_unsolved.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_push_told.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_last_verdict_repairs.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_gate_parts.py
  - python3 -m pytest -q q-system/.q-system/scripts/test_change_size.py
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_conflict_unsolved.py q-system/.q-system/tests/test_worker_push_told.py::test_the_first_build_of_the_next_run_is_told q-system/.q-system/tests/test_worker_last_verdict_repairs.py::test_the_build_for_a_refused_close_is_charged_when_nobody_reads_it
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_worker_conflict_unsolved.py
  - q-system/.q-system/tests/test_worker_push_told.py
  - q-system/.q-system/tests/test_worker_last_verdict_repairs.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_conflict_unsolved.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_push_told.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_last_verdict_repairs.py.json
run_step: "on this pull request's own validate run the whole check ends under 560 s, and the list of tests by name equals the list on main"
serves: "At least 45 of the last 50 green pull request checks in kipi-system took under 10 minutes, with no test removed, or the line is closed as not reached with the numbers."
still_open: "the 50 green pull request checks after the merge decide: at least 45 of them under 10 minutes"
---
<!-- generated-by: prd_split.py prd=linear:ASK-8014 finding=linear-dor at=2027-01-01T02:08:16Z -->

# validate stops downloading font packages from a slow Ubuntu mirror (4 of 25 runs lost 2 to 6 minutes)

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8014`

## Acceptance

A pull request check ends under 10 minutes with a margin: the three longest test files are each cut in two, so two machines share them, and a full pick is spread over twelve Linux machines and not ten. Every test and every assertion is kept and runs exactly once.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A pull request check ends under 10 minutes with a margin: the three longest test files are each cut in two, so two machines share them, and a full pick is spread over twelve Linux machines and not ten. Every test and every assertion is kept and runs exactly once.
Readers: searched MAX_PARTS, PART_TARGET_S, UNKNOWN_S, test-seconds, max-parallel and the three file names; found gate_parts.py (the one planner, whole files only), test_gate_parts.py (the number of machines written out), test-seconds.json (no entry for these files), test_worker_answers_findings.py and test_worker_push_refused.py (they import move_main from test_worker_conflict_round.py, which stays there); missing: nothing lets two machines share one test file
Writers: gate_parts.py write_plan writes plan.json; its format does not change
Callers: validate.yml job plan, through capability-gate.py --plan-out; the nightly gates.yml uses the same plan
Copies: none outside this repo runs these tests; the scripts folder goes to the other projects through the nightly sync
Deliberate break: put MAX_PARTS back to 10: test_every_test_lands_in_exactly_one_part_and_the_longest_starts_first goes red; take the declaration of a new file away: the capability gate refuses the undeclared test
Live check: on this pull request's own validate run the whole check ends under 560 s, and the list of tests by name equals the list on main

## Deliverables

<!-- Check each box when it ships. -->
- [x] validate stops downloading font packages from a slow Ubuntu mirror (4 of 25 runs lost 2 to 6 minutes)

## Amendments

### 2027-01-01T02:21:51Z
Reason: the second check only listed the tests of the new files, and a listing is no passed test; it runs one real test of each new file now

Before:
- allowed_files: ['q-system/.q-system/tests/test_worker_conflict_round.py', 'q-system/.q-system/tests/test_worker_push_refused.py', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/scripts/gate_parts.py', 'q-system/.q-system/scripts/test_gate_parts.py', 'q-system/.q-system/test-seconds.json', '.github/workflows/validate.yml', 'q-system/.q-system/tests/test_worker_conflict_unsolved.py', 'q-system/.q-system/tests/test_worker_push_told.py', 'q-system/.q-system/tests/test_worker_last_verdict_repairs.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_conflict_unsolved.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_push_told.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_last_verdict_repairs.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/scripts/test_gate_parts.py', 'python3 -m pytest --collect-only -q q-system/.q-system/tests/test_worker_conflict_unsolved.py q-system/.q-system/tests/test_worker_push_told.py q-system/.q-system/tests/test_worker_last_verdict_repairs.py']
- disallowed_files: []
- run_step: on this pull request's own validate run the whole check ends under 560 s, and the list of tests by name equals the list on main

After:
- allowed_files: ['q-system/.q-system/tests/test_worker_conflict_round.py', 'q-system/.q-system/tests/test_worker_push_refused.py', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/scripts/gate_parts.py', 'q-system/.q-system/scripts/test_gate_parts.py', 'q-system/.q-system/test-seconds.json', '.github/workflows/validate.yml', 'q-system/.q-system/tests/test_worker_conflict_unsolved.py', 'q-system/.q-system/tests/test_worker_push_told.py', 'q-system/.q-system/tests/test_worker_last_verdict_repairs.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_conflict_unsolved.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_push_told.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_last_verdict_repairs.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/scripts/test_gate_parts.py', 'python3 -m pytest -q q-system/.q-system/tests/test_worker_conflict_unsolved.py q-system/.q-system/tests/test_worker_push_told.py::test_the_first_build_of_the_next_run_is_told q-system/.q-system/tests/test_worker_last_verdict_repairs.py::test_the_build_for_a_refused_close_is_charged_when_nobody_reads_it']
- disallowed_files: []
- run_step: on this pull request's own validate run the whole check ends under 560 s, and the list of tests by name equals the list on main

### 2027-01-01T02:56:12Z
Reason: review round 1: the new halves were no longer picked for a change of the scripts they test; test_change_size.py holds both halves to the same pick, so it joins the files and the checks

Before:
- allowed_files: ['q-system/.q-system/tests/test_worker_conflict_round.py', 'q-system/.q-system/tests/test_worker_push_refused.py', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/scripts/gate_parts.py', 'q-system/.q-system/scripts/test_gate_parts.py', 'q-system/.q-system/test-seconds.json', '.github/workflows/validate.yml', 'q-system/.q-system/tests/test_worker_conflict_unsolved.py', 'q-system/.q-system/tests/test_worker_push_told.py', 'q-system/.q-system/tests/test_worker_last_verdict_repairs.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_conflict_unsolved.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_push_told.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_last_verdict_repairs.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/scripts/test_gate_parts.py', 'python3 -m pytest -q q-system/.q-system/tests/test_worker_conflict_unsolved.py q-system/.q-system/tests/test_worker_push_told.py::test_the_first_build_of_the_next_run_is_told q-system/.q-system/tests/test_worker_last_verdict_repairs.py::test_the_build_for_a_refused_close_is_charged_when_nobody_reads_it']
- disallowed_files: []
- run_step: on this pull request's own validate run the whole check ends under 560 s, and the list of tests by name equals the list on main

After:
- allowed_files: ['q-system/.q-system/tests/test_worker_conflict_round.py', 'q-system/.q-system/tests/test_worker_push_refused.py', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/scripts/gate_parts.py', 'q-system/.q-system/scripts/test_gate_parts.py', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/test-seconds.json', '.github/workflows/validate.yml', 'q-system/.q-system/tests/test_worker_conflict_unsolved.py', 'q-system/.q-system/tests/test_worker_push_told.py', 'q-system/.q-system/tests/test_worker_last_verdict_repairs.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_conflict_unsolved.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_push_told.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_last_verdict_repairs.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/scripts/test_gate_parts.py', 'python3 -m pytest -q q-system/.q-system/scripts/test_change_size.py', 'python3 -m pytest -q q-system/.q-system/tests/test_worker_conflict_unsolved.py q-system/.q-system/tests/test_worker_push_told.py::test_the_first_build_of_the_next_run_is_told q-system/.q-system/tests/test_worker_last_verdict_repairs.py::test_the_build_for_a_refused_close_is_charged_when_nobody_reads_it']
- disallowed_files: []
- run_step: on this pull request's own validate run the whole check ends under 560 s, and the list of tests by name equals the list on main
