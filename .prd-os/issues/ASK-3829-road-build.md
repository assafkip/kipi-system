---
id: ASK-3829-road-build
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_prd_road_build.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_prd_road_build.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest plugins/kipi-dsse/scripts/test_prd_road_build.py -q
required_reviews: []
work_order: stated
run_step: "after the merge, one real order with open findings is repaired through the command and its own check judges it"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "On main the command does not exist: all 8 tests are red. A session's repair is written by the most expensive model."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T01:49:32Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A session hands its build and its repair to Kimi with one command: prd_road.py build ASK-n sends the order and the open review findings to the fleet's builder, a down Kimi falls to Ergo with one reason, and the order's own check judges the edits. Proven by the script test test_prd_road_build.py. Step K2. Builder: Kimi through fleet-run.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A session hands its build and its repair to Kimi with one command: prd_road.py build ASK-n sends the order and the open review findings to the fleet's builder, a down Kimi falls to Ergo with one reason, and the order's own check judges the edits. Proven by the script test test_prd_road_build.py. Step K2. Builder: Kimi through fleet-run.sh.
Readers: searched build, repair, builder, kimi, then findings, then code_ask.py by what it does; found fleet-run.sh build (the door, takes a free prompt), prd_road.py findings (names the open findings, sends them nowhere), linear-worker.sh (does both for its own tickets only); missing: one command for a session
Writers: the builder writes files in the tree given; nothing is committed, pushed or posted
Callers: a session or an agent on an order, by hand; the agent brief gate already asks for this door
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; the plugin's marketplace clone
Deliberate break: the script part that sends the open findings to the builder, proven by test_prd_road_build.py, is taken out: a repair would be a blind build
Live check: after the merge, one real order with open findings is repaired through the command and its own check judges it

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
