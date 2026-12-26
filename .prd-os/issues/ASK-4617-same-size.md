---
id: ASK-4617-same-size
title: Same total size: cut in planned parts against not cut
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/ticket-cost-report.py
  - q-system/.q-system/scripts/test_ticket_cost_report.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_ticket_cost_report.py
required_reviews: []
work_order: stated
new_files: []
run_step: "./kipi ticket-cost"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T10:50:30Z -->

# Same total size: cut in planned parts against not cut

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

kipi ticket-cost compares tickets of about the same total size, cut into planned parts against not cut. 1. A cut is known from a stacked branch or from the words part N in the pull request, on at least two merged PRs of the ticket. 2. Tickets with one change, and tickets with several changes and no written plan, are reported apart and never called cut. 3. A group under 20 tickets says too few to decide. 4. A PR recorded under two tickets is named and both tickets stay out of the comparison. 5. Files after GitHub's first 100 are read, or the PR is named as not measured.

## Work order

Outcome: kipi ticket-cost compares tickets of about the same total size, cut into planned parts against not cut. 1. A cut is known from a stacked branch or from the words part N in the pull request, on at least two merged PRs of the ticket. 2. Tickets with one change, and tickets with several changes and no written plan, are reported apart and never called cut. 3. A group under 20 tickets says too few to decide. 4. A PR recorded under two tickets is named and both tickets stay out of the comparison. 5. Files after GitHub's first 100 are read, or the PR is named as not measured.
Readers: the lead session and agent sana read the printed report; no job runs it yet
Writers: pr-review-agent.sh through review-rounds.py record is the one writer of the ledger; this script writes nothing
Callers: kipi ticket-cost
Copies: none found
Deliberate break: Every ticket with more than one merged PR counts as cut; test_ticket_cost_report.py has to go red.
Live check: ./kipi ticket-cost

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Same total size: cut in planned parts against not cut
