---
id: ASK-3829-c4n-register-entry
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/test_worker_ticket_road.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py
required_reviews: []
work_order: stated
run_step: "prd_road.py verify passes on PR 1901 after it takes main in"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T12:30:18Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A register entry that a change adds for a test file of the same order needs no deliberate break. A changed, deleted or renamed entry, and one that names more than one file, a test outside the order or cannot be read, stays code as today.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A register entry that a change adds for a test file of the same order needs no deliberate break. A changed, deleted or renamed entry, and one that names more than one file, a test outside the order or cannot be read, stays code as today.
Readers: _change_to_break, _changed_code and _break_line in issue_runner.py, through _changed_break_paths
Writers: none, a rule that reads the change
Callers: issue_runner.py mutant --revert-change and verify, started by prd_road.py verify
Copies: the marketplace clone of kipi-dsse, moved by its own update
Deliberate break: without the change the entry of PR 1901 is named as code; each of the seven conditions taken away turns its own case red
Live check: prd_road.py verify passes on PR 1901 after it takes main in

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T12:45:05Z
Reason: the commit hook raises the plugin's version with every change to it

Before:
- allowed_files: ['plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py']
- required_checks: ['python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py']
- disallowed_files: []
- run_step: prd_road.py verify passes on PR 1901 after it takes main in

After:
- allowed_files: ['plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py']
- required_checks: ['python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py']
- disallowed_files: []
- run_step: prd_road.py verify passes on PR 1901 after it takes main in
