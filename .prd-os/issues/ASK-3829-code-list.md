---
id: ASK-3829-code-list
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-core/skills/improve/SKILL.md
  - plugins/kipi-core/.claude-plugin/plugin.json
  - q-system/.q-system/scripts/bedrock_review.py
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/code_list.py
  - q-system/.q-system/scripts/test/test_code_list.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_code_list.py.json
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_code_list.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/code_list.py
  - q-system/.q-system/scripts/test/test_code_list.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_code_list.py.json
run_step: "after the merge, the live copy prints its own list and answers one question through the verb ask, and nothing is labelled"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T22:26:48Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The script code_list.py prints every function of a repository that says what it does, read from git, so a session can search for existing code by what it does and not by its name. The door fleet-run.sh gets the verb ask: one question to Kimi with no tree and no tools. Proven by the test test_code_list.py. This is part 1 of 3 and is usable alone; code_ask.py puts both together in part 2, step 0 of the worker uses it in part 3. Builder: Kimi through fleet-run.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The script code_list.py prints every function of a repository that says what it does, read from git, so a session can search for existing code by what it does and not by its name. The door fleet-run.sh gets the verb ask: one question to Kimi with no tree and no tools. Proven by the test test_code_list.py. This is part 1 of 3 and is usable alone; code_ask.py puts both together in part 2, step 0 of the worker uses it in part 3. Builder: Kimi through fleet-run.sh.
Readers: searched CAPABILITY-MAP, improve_ground.py, closed box, then already built, code_ask, by what it does; found capability-map-gen.py (lists scripts, not functions), improve_ground.py (compares words with lessons and a short list of named files), ticket_step0.py (the one should-exist decision), bedrock_review.py and fleet-run.sh (the door to Kimi, for builds and reviews of a change only); missing: a question by meaning, answered with file and line
Writers: none: code_list.py only reads git and prints; the verb ask only prints the answer
Callers: the improve skill, on adopt; a session through the plain command; code_ask.py from part 2 on
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the documented-only filter, a function in code_list.py proven by the script test_code_list.py, lets a function without a description through: the list fills with lines that say nothing
Live check: after the merge, the live copy prints its own list and answers one question through the verb ask, and nothing is labelled

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T22:40:52Z
Reason: the wiring check wants a real caller in this PR: the improve skill searches the functions on adopt

Before:
- allowed_files: ['q-system/.q-system/scripts/bedrock_review.py', 'q-system/.q-system/scripts/fleet-run.sh', 'q-system/.q-system/scripts/code_list.py', 'q-system/.q-system/scripts/test/test_code_list.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_code_list.py.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_code_list.py']
- disallowed_files: []
- run_step: after the merge, the live copy prints its own list and answers one question through the verb ask, and nothing is labelled

After:
- allowed_files: ['plugins/kipi-core/skills/improve/SKILL.md', 'plugins/kipi-core/.claude-plugin/plugin.json', 'q-system/.q-system/scripts/bedrock_review.py', 'q-system/.q-system/scripts/fleet-run.sh', 'q-system/.q-system/scripts/code_list.py', 'q-system/.q-system/scripts/test/test_code_list.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_code_list.py.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_code_list.py']
- disallowed_files: []
- run_step: after the merge, the live copy prints its own list and answers one question through the verb ask, and nothing is labelled
