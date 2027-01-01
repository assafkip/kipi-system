---
id: ASK-8014-slowest-files
title: validate stops downloading font packages from a slow Ubuntu mirror (4 of 25 runs lost 2 to 6 minutes)
status: in-progress
priority: p1
parent_prd: linear:ASK-8014
allowed_files:
  - q-system/.q-system/tests/fixtures/road_world.py
  - q-system/.q-system/tests/test_road_world.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_road_world.py.json
  - q-system/.q-system/scripts/test/test-review-chain.sh
  - q-system/.q-system/scripts/gate_parts.py
  - q-system/.q-system/scripts/test_gate_parts.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_road_world.py
  - python3 -m pytest -q q-system/.q-system/scripts/test_gate_parts.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_road_world.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_road_world.py.json
run_step: "on this pull request's own validate run, the slowest Linux machine and the seconds of test_worker_last_verdict.py and test-review-chain.sh are below the middle of the 50 runs before it"
serves: "At least 45 of the last 50 green pull request checks in kipi-system took under 10 minutes, with no test removed, or the line is closed as not reached with the numbers."
still_open: "the 50 green pull request checks after the merge decide: at least 45 of them under 10 minutes, or a second attempt"
---
<!-- generated-by: prd_split.py prd=linear:ASK-8014 finding=linear-dor at=2027-01-01T00:41:28Z -->

# validate stops downloading font packages from a slow Ubuntu mirror (4 of 25 runs lost 2 to 6 minutes)

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8014`

## Acceptance

The slowest test machine of a pull request check ends about a minute sooner, with every test and every assertion kept: the longest test files no longer sleep for a head that cannot move, and the planner no longer puts a test that needs a whole machine behind a very long one.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The slowest test machine of a pull request check ends about a minute sooner, with every test and every assertion kept: the longest test files no longer sleep for a head that cannot move, and the planner no longer puts a test that needs a whole machine behind a very long one.
Readers: searched road_world, test-seconds, MAX_PARTS, gate_parts, sleep 3 on origin/main; found gate_parts.py divide (the one planner), capability-gate.py run_jobs (four workers, then the serial tests one by one), road_world.py (the made-up world of six of the nine longest files) and the same sleep stand-in in six other reviewer tests; missing: the world and test-review-chain.sh do not use that stand-in, and the planner does not know that a serial test starts only after the longest file
Writers: gate_parts.py write_plan writes plan.json; its format does not change
Callers: validate.yml job plan, through capability-gate.py --plan-out; the nightly gates.yml uses the same plan
Copies: none outside this repo runs these tests; the scripts folder goes to the other projects through the nightly sync
Deliberate break: give divide the old rule back, seconds added up with no end of the longest file: the new planner test goes red; take the sleep stand-in or the second look out of road_world.py: test_road_world.py goes red
Live check: on this pull request's own validate run, the slowest Linux machine and the seconds of test_worker_last_verdict.py and test-review-chain.sh are below the middle of the 50 runs before it

## Deliverables

<!-- Check each box when it ships. -->
- [ ] validate stops downloading font packages from a slow Ubuntu mirror (4 of 25 runs lost 2 to 6 minutes)
