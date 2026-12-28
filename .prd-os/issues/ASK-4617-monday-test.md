---
id: ASK-4617-monday-test
title: The test of the morning deliverables is green on Mondays too
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - plugins/kipi-core/kipi-mcp/tests/test_morning_init.py
  - plugins/kipi-core/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - bash -c 'cd plugins/kipi-core/kipi-mcp && PYTHONPATH=src python3 -m pytest -q tests/test_morning_init.py'
required_reviews: []
work_order: stated
new_files: []
run_step: "bash -c 'cd plugins/kipi-core/kipi-mcp && PYTHONPATH=src python3 -m pytest -q tests/test_morning_init.py'"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-28T17:18:49Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

The test of the morning deliverables is green on every day of the week. Scar: test_all_present gives no date, so the code takes today; on a Monday it also asks for the content intelligence record, which the test does not store. The test went red on Monday 2026-12-28 on PR 1803 and is red every Monday for each change that picks it. The rule: 1. The test names its day. 2. A Tuesday passes with the six daily records. 3. A Monday with the same six records misses the content intelligence record and nothing else, and passes when it is there. The code under test does not change.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The test of the morning deliverables is green on every day of the week. Scar: test_all_present gives no date, so the code takes today; on a Monday it also asks for the content intelligence record, which the test does not store. The test went red on Monday 2026-12-28 on PR 1803 and is red every Monday for each change that picks it. The rule: 1. The test names its day. 2. A Tuesday passes with the six daily records. 3. A Monday with the same six records misses the content intelligence record and nothing else, and passes when it is there. The code under test does not change.
Readers: capability-gate.py starts the test file; morning_init.deliverables_check is the code it reads
Writers: none found
Callers: validate.yml job tests
Copies: none found
Deliberate break: The Monday record is no longer asked for; the Monday case has to go red.
Live check: bash -c 'cd plugins/kipi-core/kipi-mcp && PYTHONPATH=src python3 -m pytest -q tests/test_morning_init.py'

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
