---
id: ASK-3829-build-says
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_prd_road_build.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest plugins/kipi-dsse/scripts/test_prd_road_build.py -q
required_reviews: []
work_order: stated
run_step: "one real order is built through the command on the live copy"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "The six minors of the two reads of PR 1969: a failed builder's reason reaches nobody, and a hung one holds the command for ever."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T02:33:16Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

prd_road.py build says what the builder said, also when it dropped a change; a builder without an end is stopped; a machine fault is exit 75; an answered finding is not built again; an edit of the order is named. Proven by the script test test_prd_road_build.py. Step K2, the minors of PR 1969. Builder: by hand, a few lines each.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: prd_road.py build says what the builder said, also when it dropped a change; a builder without an end is stopped; a machine fault is exit 75; an answered finding is not built again; an edit of the order is named. Proven by the script test test_prd_road_build.py. Step K2, the minors of PR 1969. Builder: by hand, a few lines each.
Readers: searched KILLED, communicate, NOT KEPT, KIPI_FLEET_RUN; the file has the exit-75 rule for killed checks in _step, build_order did not use it; KIPI_FLEET_RUN is the fleet's mark in fleet_door.py
Writers: none new
Callers: a session, by hand
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; the plugin's marketplace clone
Deliberate break: the script part that stops a builder without an end, proven by test_prd_road_build.py, is taken out: the command hangs
Live check: one real order is built through the command on the live copy

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
