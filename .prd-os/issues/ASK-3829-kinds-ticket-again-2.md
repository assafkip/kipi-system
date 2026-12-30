---
id: ASK-3829-kinds-ticket-again-2
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/test_change_size.py
  - q-system/.q-system/scripts/linear-dor-drafter.py
  - q-system/.q-system/scripts/linear-worker.sh
  - plugins/prd-os/scripts/prd_split.py
  - plugins/prd-os/tests/test_prd_split_from_linear.py
  - plugins/prd-os/.claude-plugin/plugin.json
  - plugins/kipi-dsse/scripts/check_budget.py
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/scripts/test_prd_road.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py
  - python3 -m pytest -q -p no:cacheprovider plugins/prd-os/tests/test_prd_split_from_linear.py
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py::test_a_page_whose_old_version_opened_too_is_verified
required_reviews: []
work_order: stated
new_files: []
run_step: "a real page wish goes through the real drafter to a closed order on a copy, with no test and no model read"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T21:33:36Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

Repair after the close of ASK-3829-kinds-ticket, on PR 1955. 1. GitHub's verify job was red: it names main's change-size.py in KIPI_SIZE_CLASSIFIER, and the new test of prd_road.py let that through. The test drops it. 2. The minor of both readers: a test that is there already and that the page ticket names is kept, because it guards the page. A ticket for page look, content, data or notes asks for no test. The founder asked for exactly this for a website design change. 1. change-size.py answers the kind of a ticket's files before the change is there, and --opens is the one check of such a ticket: the page shows something, the data parses, and no code came into the change after the order was made. 2. prd_split.py gives such a ticket that check, whatever its Check line says; a script beside the page needs its test as before. 3. The drafter writes `it opens, no test` for such files, and the two builder prompts say that no reproducer is needed. 4. prd_road.py verify takes a green check with the change undone when the kind needs no test. Searched on origin/main: Check line, red-first, reproducer first, names no command, _dor_checks, _rca_checks, _lesson_checks, nothing to take away; found: prd_split.py refuses a ticket without a test command in two places, the drafter's two prompts ask for one, linear-worker.sh asks both builders for a red reproducer, prd_road.py refuses a check that stays green. Missing: the kind at these places.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Repair after the close of ASK-3829-kinds-ticket, on PR 1955. 1. GitHub's verify job was red: it names main's change-size.py in KIPI_SIZE_CLASSIFIER, and the new test of prd_road.py let that through. The test drops it. 2. The minor of both readers: a test that is there already and that the page ticket names is kept, because it guards the page. A ticket for page look, content, data or notes asks for no test. The founder asked for exactly this for a website design change. 1. change-size.py answers the kind of a ticket's files before the change is there, and --opens is the one check of such a ticket: the page shows something, the data parses, and no code came into the change after the order was made. 2. prd_split.py gives such a ticket that check, whatever its Check line says; a script beside the page needs its test as before. 3. The drafter writes `it opens, no test` for such files, and the two builder prompts say that no reproducer is needed. 4. prd_road.py verify takes a green check with the change undone when the kind needs no test. Searched on origin/main: Check line, red-first, reproducer first, names no command, _dor_checks, _rca_checks, _lesson_checks, nothing to take away; found: prd_split.py refuses a ticket without a test command in two places, the drafter's two prompts ask for one, linear-worker.sh asks both builders for a red reproducer, prd_road.py refuses a check that stays green. Missing: the kind at these places.
Readers: prd_road.py open and linear-dor-drafter.py order_problem, both through prd_split.py
Writers: prd_split.py, the one writer of an order made from a ticket
Callers: linear-worker.sh road_open, prd_road.py open_order
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: A page ticket loses the test that it names and that exists; the case 'kept' has to be red.
Live check: a real page wish goes through the real drafter to a closed order on a copy, with no test and no model read

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
