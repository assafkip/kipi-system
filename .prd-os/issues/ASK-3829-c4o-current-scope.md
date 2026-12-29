---
id: ASK-3829-c4o-current-scope
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/test_worker_ticket_road.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py
required_reviews: []
work_order: stated
run_step: "in a tree of main, an order whose text changed after approve is refused by verify and passes after amend"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T13:34:13Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

mutant, verify and close refuse when the files or checks in the order's text differ from the scope frozen from it, and name the field and the amend command. A ticked box or a status is no difference.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: mutant, verify and close refuse when the files or checks in the order's text differ from the scope frozen from it, and name the field and the amend command. A ticked box or a status is no difference.
Readers: mutant, verify and close in issue_runner.py, through _outdated_scope
Writers: load, approve, amend and reopen freeze the scope, unchanged
Callers: prd_road.py verify and seal; a person at the command line
Copies: the marketplace clone of kipi-dsse, moved by its own update
Deliberate break: the guard taken out of mutant, of verify or of close turns the scope cases red
Live check: in a tree of main, an order whose text changed after approve is refused by verify and passes after amend

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
