---
id: ASK-4617-ticket-report
title: One report per ticket: size, rounds, first read
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/ticket-cost-report.py
  - q-system/.q-system/scripts/test_ticket_cost_report.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_ticket_cost_report.py.json
  - kipi
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_ticket_cost_report.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/ticket-cost-report.py
  - q-system/.q-system/scripts/test_ticket_cost_report.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_ticket_cost_report.py.json
run_step: "./kipi ticket-cost"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T10:17:02Z -->

# One report per ticket: size, rounds, first read

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

One read-only script prints, per ticket, the size of each PR, its review rounds and whether the first read approved it, and compares changes up to the limit with bigger ones. 1. Rounds come from the reviewer's own ledger, so a carried approval, a failed run and a read a gate refused are not counted. Two readers of one head are one round. 2. The verdict comes from pr-verdict-lib.sh, the size from GitHub with the filter of change-size.py. 3. The parts of a ticket are counted together. 4. A record that cannot be read is named and counted. 5. The report says what the comparison cannot show.

## Work order

Outcome: One read-only script prints, per ticket, the size of each PR, its review rounds and whether the first read approved it, and compares changes up to the limit with bigger ones. 1. Rounds come from the reviewer's own ledger, so a carried approval, a failed run and a read a gate refused are not counted. Two readers of one head are one round. 2. The verdict comes from pr-verdict-lib.sh, the size from GitHub with the filter of change-size.py. 3. The parts of a ticket are counted together. 4. A record that cannot be read is named and counted. 5. The report says what the comparison cannot show.
Readers: the lead session and agent sana read the printed report; no job runs it yet
Writers: pr-review-agent.sh through review-rounds.py record is the one writer of the ledger; this script writes nothing
Callers: kipi ticket-cost runs it by hand; the daily job review-outcome-watch.py gets its line in a later part
Copies: none found
Deliberate break: The second reader's ledger is not read any more; test_ticket_cost_report.py has to go red.
Live check: ./kipi ticket-cost

## Deliverables

<!-- Check each box when it ships. -->
- [ ] One report per ticket: size, rounds, first read
