---
id: ASK-3829-r3c-drafter
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-dor-drafter.py
  - q-system/.q-system/tests/test_dor_draft_is_an_order.py
  - q-system/.q-system/scripts/test/test-linear-dor-drafter-redrive.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_dor_draft_is_an_order.py
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py
  - bash q-system/.q-system/scripts/test/test-linear-dor-drafter-redrive.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "from the jobs' copy, the drafter runs on the 13 named tickets, and prd_split.py accepts more of them than the 0 of 13 before"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T00:32:18Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

linear-dor-drafter.py asks the order maker, prd_split.py, before a draft counts as ready. A refused draft keeps needs-scope, or gets it when it was a first draft, is counted, and its reason goes into the next attempt. The model gets a read-only list of the repository's files that match the ticket's words. After three refusals the ticket ends with the last reason and the next step written on it.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: linear-dor-drafter.py asks the order maker, prd_split.py, before a draft counts as ready. A refused draft keeps needs-scope, or gets it when it was a first draft, is counted, and its reason goes into the next attempt. The model gets a read-only list of the repository's files that match the ticket's words. After three refusals the ticket ends with the last reason and the next step written on it.
Readers: linear-worker.sh picks a ticket without needs-scope; prd_split.py makes the order from the section; the next run of linear-dor-drafter.py reads its own marker
Writers: linear-dor-drafter.py apply_write, the one write path to the description and the needs-scope label
Callers: kipi dor, from com.kipi.linear-dor every two hours; linear-worker.sh hand_to_drafter
Copies: ~/.local/state/kipi/jobs/com.kipi.linear-dor/kipi-system and ~/.local/state/kipi/dispatch/kipi-system, moved by their own jobs
Deliberate break: a draft is written without asking the order maker, as on main today; the refused cases of test_dor_draft_is_an_order.py have to go red.
Live check: from the jobs' copy, the drafter runs on the 13 named tickets, and prd_split.py accepts more of them than the 0 of 13 before

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T00:41:09Z
Reason: a fixture of the redrive suite quotes the section heading in a code block, which prd_split.py reads as the section

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-dor-drafter.py', 'q-system/.q-system/tests/test_dor_draft_is_an_order.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_dor_draft_is_an_order.py', 'python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py']
- disallowed_files: []
- run_step: from the jobs' copy, the drafter runs on the 13 named tickets, and prd_split.py accepts more of them than the 0 of 13 before

After:
- allowed_files: ['q-system/.q-system/scripts/linear-dor-drafter.py', 'q-system/.q-system/tests/test_dor_draft_is_an_order.py', 'q-system/.q-system/scripts/test/test-linear-dor-drafter-redrive.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_dor_draft_is_an_order.py', 'python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py', 'bash q-system/.q-system/scripts/test/test-linear-dor-drafter-redrive.sh']
- disallowed_files: []
- run_step: from the jobs' copy, the drafter runs on the 13 named tickets, and prd_split.py accepts more of them than the 0 of 13 before
