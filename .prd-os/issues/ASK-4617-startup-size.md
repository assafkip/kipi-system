---
id: ASK-4617-startup-size
title: Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
status: closed
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/sana-startup.json
  - q-system/.q-system/proposals/sana-size-line.json
  - q-system/.q-system/tests/test_sana_agent_startup.py
  - q-system/.q-system/tests/test_small_change_rule.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_sana_agent_startup.py -k "not live_sana_agent"
  - python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/proposals/sana-size-line.json
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_sana_agent_startup.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-27T02:30:17Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

The start-up record of the sana agent carries the small-PR bullet, and a proposal brings the live agent file to it. 1. `fleet_rules_block` ends with one more bullet: keep every PR under the number in change-size.py, cut a bigger ticket into parts, look for the same fault everywhere. 2. A new proposal, sana-size-line.json, inserts only that bullet above the RULE-2026-11-13-LEAN lines. The older block proposal is applied already and stays as it is. 3. The old block plus the new bullet is the record word for word; the proposal applied twice changes nothing the second time.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The start-up record of the sana agent carries the small-PR bullet, and a proposal brings the live agent file to it. 1. `fleet_rules_block` ends with one more bullet: keep every PR under the number in change-size.py, cut a bigger ticket into parts, look for the same fault everywhere. 2. A new proposal, sana-size-line.json, inserts only that bullet above the RULE-2026-11-13-LEAN lines. The older block proposal is applied already and stays as it is. 3. The old block plus the new bullet is the record word for word; the proposal applied twice changes nothing the second time.
Readers: a sana subagent reads the live agent file at start-up; test_sana_agent_startup.py compares that file with the record, daily through fleet-health-daily.py
Writers: apply-claude-changes.sh writes the live agent file from the proposal
Callers: the lead runs apply-claude-changes.sh with the new proposal after the merge
Copies: ~/.claude/agents/sana.md, changed by the proposal only
Deliberate break: The record names another number than change-size.py; test_small_change_rule.py has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_sana_agent_startup.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Amendments

### 2026-12-27T02:34:42Z
Reason: the live-file test is marked outside_state: it reads the live sana agent file, which gets the bullet only after the merge. verify.sh leaves these tests out the same way. The run step after the merge still runs it.

Before:
- allowed_files: ['q-system/.q-system/sana-startup.json', 'q-system/.q-system/proposals/sana-size-line.json', 'q-system/.q-system/tests/test_sana_agent_startup.py', 'q-system/.q-system/tests/test_small_change_rule.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_sana_agent_startup.py', 'python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_sana_agent_startup.py

After:
- allowed_files: ['q-system/.q-system/sana-startup.json', 'q-system/.q-system/proposals/sana-size-line.json', 'q-system/.q-system/tests/test_sana_agent_startup.py', 'q-system/.q-system/tests/test_small_change_rule.py']
- required_checks: ['python3 -m pytest -q -m "not outside_state" q-system/.q-system/tests/test_sana_agent_startup.py', 'python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_sana_agent_startup.py

### 2026-12-27T02:35:15Z
Reason: same two live-file tests left out, now with -k: verify counts a -m filter as tests that never ran. The run step after the merge runs them.

Before:
- allowed_files: ['q-system/.q-system/sana-startup.json', 'q-system/.q-system/proposals/sana-size-line.json', 'q-system/.q-system/tests/test_sana_agent_startup.py', 'q-system/.q-system/tests/test_small_change_rule.py']
- required_checks: ['python3 -m pytest -q -m "not outside_state" q-system/.q-system/tests/test_sana_agent_startup.py', 'python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_sana_agent_startup.py

After:
- allowed_files: ['q-system/.q-system/sana-startup.json', 'q-system/.q-system/proposals/sana-size-line.json', 'q-system/.q-system/tests/test_sana_agent_startup.py', 'q-system/.q-system/tests/test_small_change_rule.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_sana_agent_startup.py -k "not live_sana_agent"', 'python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_sana_agent_startup.py
