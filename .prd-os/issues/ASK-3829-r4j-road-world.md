---
id: ASK-3829-r4j-road-world
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/tests/test_approval_carry_writer.py
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - q-system/.q-system/tests/fixtures/road_world.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_approval_carry_writer.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/fixtures/road_world.py
run_step: "the test shard that runs test_approval_carry_writer.py is green on main"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T11:35:50Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A test world runs the real converge.sh with its own carry, worker and prd_road.py on one ticket and one pull request. In report mode an approved PR stays approved and armed over three converge runs, with one build and one read.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A test world runs the real converge.sh with its own carry, worker and prd_road.py on one ticket and one pull request. In report mode an approved PR stays approved and armed over three converge runs, with one build and one read.
Readers: order ASK-3829-r4i-worker-close adds the mode on and the held seals to the same world
Writers: none, tests only
Callers: the CI test shards
Copies: none
Deliberate break: tests only, nothing to take away; with the scripts of PR 1839's head 8c1b0bc65 the report case is red, its order gets closed
Live check: the test shard that runs test_approval_carry_writer.py is green on main

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
