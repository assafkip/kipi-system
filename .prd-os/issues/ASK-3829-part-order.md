---
id: ASK-3829-part-order
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/prd-os/scripts/prd_split.py
  - q-system/.q-system/scripts/parallel_eligibility.py
  - plugins/prd-os/tests/test_prd_split_from_linear.py
  - q-system/.q-system/tests/test_parallel_eligibility.py
  - plugins/prd-os/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider plugins/prd-os/tests/test_prd_split_from_linear.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_parallel_eligibility.py
required_reviews: []
work_order: stated
new_files: []
run_step: "the saved real drafts realg.1, realg.2 and realb.1 are read as each of their three parts, and each part gets its own test"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T15:36:49Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The order for a build is made from the open part of a ticket. A ticket has one Check line, so the order of part 2 got part 1's test, and the proof that the test fails without the change refused it three times. After a redraft the order got every command in backticks of the whole ticket: also part 3's test, which does not exist yet, and a python command from a sentence. Measured on 1d3faaeef with two drafts of the real drafter. 1. prd_split.py reads a ticket that is cut into parts as its first open part: that part's own test command and its text as the outcome; the Files line stays whole. 2. A part without a command of its own takes the ticket's Check. A ticket without open parts is read as before. 3. The check for runs side by side counts the same test among the files. Searched on origin/main: ticket_parts, Parts:, Check:, _check_value, dor_files_value, _dor_fields, _entry_from_dor, from_diff; found: ticket_parts in exec_ticket_gate.py is the one reader of part lines, _entry_from_dor in prd_split.py is the one door for the worker, the again-order, prd_road.py and the drafter's own check, and never asks for parts; parallel_eligibility.py reads the Check for its test file; part_note already tells the builder its part; triage and routing ask only for the files of the whole ticket. Missing: the open part at that one door.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The order for a build is made from the open part of a ticket. A ticket has one Check line, so the order of part 2 got part 1's test, and the proof that the test fails without the change refused it three times. After a redraft the order got every command in backticks of the whole ticket: also part 3's test, which does not exist yet, and a python command from a sentence. Measured on 1d3faaeef with two drafts of the real drafter. 1. prd_split.py reads a ticket that is cut into parts as its first open part: that part's own test command and its text as the outcome; the Files line stays whole. 2. A part without a command of its own takes the ticket's Check. A ticket without open parts is read as before. 3. The check for runs side by side counts the same test among the files. Searched on origin/main: ticket_parts, Parts:, Check:, _check_value, dor_files_value, _dor_fields, _entry_from_dor, from_diff; found: ticket_parts in exec_ticket_gate.py is the one reader of part lines, _entry_from_dor in prd_split.py is the one door for the worker, the again-order, prd_road.py and the drafter's own check, and never asks for parts; parallel_eligibility.py reads the Check for its test file; part_note already tells the builder its part; triage and routing ask only for the files of the whole ticket. Missing: the open part at that one door.
Readers: prd_road.py open through prd_split.py --from-linear, linear-dor-drafter.py order_problem, parallel_eligibility.py dor_files
Writers: prd_split.py, the one writer of an order made from a ticket
Callers: linear-worker.sh road_open, prd_road.py open_order
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: The order maker reads the whole ticket again; the order of part 2 has to get the wrong test in the test.
Live check: the saved real drafts realg.1, realg.2 and realb.1 are read as each of their three parts, and each part gets its own test

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T16:05:05Z
Reason: second read of PR 1948: the Files line stays whole

Before:
- allowed_files: ['plugins/prd-os/scripts/prd_split.py', 'q-system/.q-system/scripts/parallel_eligibility.py', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'q-system/.q-system/tests/test_parallel_eligibility.py', 'plugins/prd-os/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_parallel_eligibility.py']
- disallowed_files: []
- run_step: the saved real drafts realg.1, realg.2 and realb.1 are read as each of their three parts, and each part gets its own test

After:
- allowed_files: ['plugins/prd-os/scripts/prd_split.py', 'q-system/.q-system/scripts/parallel_eligibility.py', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'q-system/.q-system/tests/test_parallel_eligibility.py', 'plugins/prd-os/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_parallel_eligibility.py']
- disallowed_files: []
- run_step: the saved real drafts realg.1, realg.2 and realb.1 are read as each of their three parts, and each part gets its own test
