---
id: ASK-3829-code-ask-again-2
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-core/skills/improve/SKILL.md
  - plugins/kipi-core/.claude-plugin/plugin.json
  - q-system/.q-system/scripts/code_ask.py
  - q-system/.q-system/scripts/test/test_code_ask.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_code_ask.py.json
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_code_ask.py
  - python3 -m pytest -q q-system/.q-system/tests/test_no_handoff_to_nobody.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/code_ask.py
  - q-system/.q-system/scripts/test/test_code_ask.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_code_ask.py.json
run_step: "after the merge, the live copy is asked about two real tickets from the queue, dry, and nothing is labelled"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T23:45:29Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The script code_ask.py asks Kimi which existing code already does what a text wants, judged by what the code does, and checks every named line against git, proven by the test test_code_ask.py. It answers does, part or none with file and line, or says not checked with the reason, inside one time limit. A part is a hint and stops nothing. The improve skill asks it on adopt. This is part 2 of 3; step 0 of the worker uses it in part 3. Builder: Kimi through fleet-run.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The script code_ask.py asks Kimi which existing code already does what a text wants, judged by what the code does, and checks every named line against git, proven by the test test_code_ask.py. It answers does, part or none with file and line, or says not checked with the reason, inside one time limit. A part is a hint and stops nothing. The improve skill asks it on adopt. This is part 2 of 3; step 0 of the worker uses it in part 3. Builder: Kimi through fleet-run.sh.
Readers: searched CAPABILITY-MAP, improve_ground.py, closed box, then already built, code_ask, by what it does; found capability-map-gen.py (lists scripts, not functions), improve_ground.py (compares words with lessons and a short list of named files), ticket_step0.py (the one should-exist decision), bedrock_review.py and fleet-run.sh (the door to Kimi, for builds and reviews of a change only); missing: a question by meaning, answered with file and line
Writers: code_ask.py saves one answer for each text and repository, in its own folder; nothing else writes there
Callers: the improve skill, on adopt; a session through the plain command; ticket_step0.py from part 3 on
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the line check, a function in code_ask.py proven by the script test_code_ask.py, takes every line the model names: an invented line reads as existing code
Live check: after the merge, the live copy is asked about two real tickets from the queue, dry, and nothing is labelled

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T00:37:29Z
Reason: reopened from bb19e6a9a0fb: seal at a commit that holds the order file

Before:
- allowed_files: ['plugins/kipi-core/skills/improve/SKILL.md', 'plugins/kipi-core/.claude-plugin/plugin.json', 'q-system/.q-system/scripts/code_ask.py', 'q-system/.q-system/scripts/test/test_code_ask.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_code_ask.py.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_code_ask.py', 'python3 -m pytest -q q-system/.q-system/tests/test_no_handoff_to_nobody.py']
- disallowed_files: []

After:
- allowed_files: ['plugins/kipi-core/skills/improve/SKILL.md', 'plugins/kipi-core/.claude-plugin/plugin.json', 'q-system/.q-system/scripts/code_ask.py', 'q-system/.q-system/scripts/test/test_code_ask.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_code_ask.py.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_code_ask.py', 'python3 -m pytest -q q-system/.q-system/tests/test_no_handoff_to_nobody.py']
- disallowed_files: []
