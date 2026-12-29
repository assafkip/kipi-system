---
id: ASK-3829-sana-lessons
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/sana-startup.json
  - q-system/.q-system/proposals/sana-whole-first.json
  - q-system/.q-system/tests/test_sana_agent_startup.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_sana_agent_startup.py -k "not live_sana_agent"
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/proposals/sana-whole-first.json
run_step: "python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_sana_agent_startup.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T17:43:58Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The start-up record of the sana agent carries the section 'Look at the whole before you build', which is live already. 1. sana-startup.json holds the section word for word (whole_first_block) and why it is there. 2. The proposal sana-whole-first.json, applied on 2026-12-29, is in the repo and its text is the record's. 3. The test holds that the proposal only adds, touches the sana agent file alone, carries its own Rule-ID once, and that an agent file without the section gains it exactly once. Nothing is applied by this change.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The start-up record of the sana agent carries the section 'Look at the whole before you build', which is live already. 1. sana-startup.json holds the section word for word (whole_first_block) and why it is there. 2. The proposal sana-whole-first.json, applied on 2026-12-29, is in the repo and its text is the record's. 3. The test holds that the proposal only adds, touches the sana agent file alone, carries its own Rule-ID once, and that an agent file without the section gains it exactly once. Nothing is applied by this change.
Readers: a sana subagent reads the live agent file at start-up; test_sana_agent_startup.py compares that file with the record, daily through fleet-health-daily.py
Writers: apply-claude-changes.sh wrote the live agent file from the proposal on 2026-12-29; no script writes the record
Callers: none new: the proposal is applied already and is not applied again
Copies: ~/.claude/agents/sana.md, changed by the proposal only
Deliberate break: One word of the section differs between the record and the proposal; the test has to go red.
Live check: python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_sana_agent_startup.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
