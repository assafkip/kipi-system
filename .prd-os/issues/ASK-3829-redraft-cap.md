---
id: ASK-3829-redraft-cap
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/linear-dor-drafter.py
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/tests/test_hold_label_consumers.py
  - q-system/.q-system/scripts/test/test_cap_ladder_redraft_cap.py
  - q-system/.q-system/tests/test_dor_draft_is_an_order.py
  - q-system/.q-system/tests/test_ticket_parts.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_redraft_cap.py.json
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_redraft_cap.py
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
  - bash q-system/.q-system/scripts/test/test-linear-dor-drafter-redrive.sh
  - python3 -m pytest -q q-system/.q-system/tests/test_dor_draft_is_an_order.py q-system/.q-system/tests/test_ticket_parts.py
required_reviews: []
work_order: stated
run_step: "after the merge, a dry run of the live copy names ASK-7223, ASK-7614 and ASK-3678 as redraftcap and leaves ASK-3829 alone while its PRs are open"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T18:51:11Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A ticket whose three redrafts are spent is taken by cap-ladder.py as a cap: each rung hands the drafter one more draft, with the RCA on the ticket, and the last rung ends the ticket. A ticket with an open PR is not taken. Builder: Kimi through fleet-run.sh, then Ergo.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A ticket whose three redrafts are spent is taken by cap-ladder.py as a cap: each rung hands the drafter one more draft, with the RCA on the ticket, and the last rung ends the ticket. A ticket with an open PR is not taken. Builder: Kimi through fleet-run.sh, then Ergo.
Readers: searched redraft cap, redrafts=, terminal and needs-scope, then spent, stranded and after_cap; found linear-dor-drafter.py as the one reader and writer of the mark, cap-ladder.py find_caps as the one place that names a cap, hold-label-consumers.json with after_cap naming ASK-4092, cancelled 2026-12-07; missing: nobody takes a spent ticket
Writers: linear-dor-drafter.py writes the mark; cap-ladder.py hands one draft back with the drafter's own function, through its existing describe write
Callers: com.kipi.cap-ladder every 2 h, cap-ladder.py --issue by hand
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: find_caps does not get the spent tickets: rungs 1 to 4 are never taken and the ticket never ends
Live check: after the merge, a dry run of the live copy names ASK-7223, ASK-7614 and ASK-3678 as redraftcap and leaves ASK-3829 alone while its PRs are open

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T19:24:03Z
Reason: Two more test files read the old next-step text of a spent ticket (round 1, finding 3)

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/linear-dor-drafter.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/tests/test_hold_label_consumers.py', 'q-system/.q-system/scripts/test/test_cap_ladder_redraft_cap.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_redraft_cap.py.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder_redraft_cap.py', 'python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py', 'bash q-system/.q-system/scripts/test/test-linear-dor-drafter-redrive.sh']
- disallowed_files: []
- run_step: after the merge, a dry run of the live copy names ASK-7223, ASK-7614 and ASK-3678 as redraftcap and leaves ASK-3829 alone while its PRs are open

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/linear-dor-drafter.py', 'q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/tests/test_hold_label_consumers.py', 'q-system/.q-system/scripts/test/test_cap_ladder_redraft_cap.py', 'q-system/.q-system/tests/test_dor_draft_is_an_order.py', 'q-system/.q-system/tests/test_ticket_parts.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_redraft_cap.py.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder_redraft_cap.py', 'python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py', 'bash q-system/.q-system/scripts/test/test-linear-dor-drafter-redrive.sh', 'python3 -m pytest -q q-system/.q-system/tests/test_dor_draft_is_an_order.py q-system/.q-system/tests/test_ticket_parts.py']
- disallowed_files: []
- run_step: after the merge, a dry run of the live copy names ASK-7223, ASK-7614 and ASK-3678 as redraftcap and leaves ASK-3829 alone while its PRs are open
