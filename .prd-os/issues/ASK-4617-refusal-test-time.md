---
id: ASK-4617-refusal-test-time
title: The worker refusal test runs as three files beside each other
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
  - q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh
  - q-system/.q-system/scripts/test/test-linear-worker-refusal-join.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-linear-worker-refusal-cut.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-linear-worker-refusal-join.sh.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
  - bash q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh
  - bash q-system/.q-system/scripts/test/test-linear-worker-refusal-join.sh
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh
  - q-system/.q-system/scripts/test/test-linear-worker-refusal-join.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-linear-worker-refusal-cut.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-linear-worker-refusal-join.sh.json
run_step: "bash q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-27T07:07:19Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

The worker refusal test runs as three files beside each other, each with about a third of the time. Scar: PR 1788 went red on 2026-12-26 with all checks ok, because test-linear-worker-refusal.sh was cut off by the clock at 60.0 s; it had taken 42.9, 48.2 and 49.5 s in the runs before. The rule: 1. The one body stays in test-linear-worker-refusal.sh and takes the name of a part: refusal (the default), cut or join. 2. Two small files next to it start the parts cut and join, and each has its own declaration, so the check on GitHub starts all three. 3. All 33 checks of today run in exactly one part: 16, 9 and 8. 4. A part that ran another number of checks than it must is red. 5. An unknown part name is red. No check is dropped, and no time is raised.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The worker refusal test runs as three files beside each other, each with about a third of the time. Scar: PR 1788 went red on 2026-12-26 with all checks ok, because test-linear-worker-refusal.sh was cut off by the clock at 60.0 s; it had taken 42.9, 48.2 and 49.5 s in the runs before. The rule: 1. The one body stays in test-linear-worker-refusal.sh and takes the name of a part: refusal (the default), cut or join. 2. Two small files next to it start the parts cut and join, and each has its own declaration, so the check on GitHub starts all three. 3. All 33 checks of today run in exactly one part: 16, 9 and 8. 4. A part that ran another number of checks than it must is red. 5. An unknown part name is red. No check is dropped, and no time is raised.
Readers: capability-gate.py reads the declarations and starts each declared test
Writers: none, the test writes only into its own temporary folder
Callers: capability-gate.py through the declarations in expected_tests, on GitHub in validate.yml
Copies: none, both new files start the one body
Deliberate break: The worker no longer cuts a change that is too big; the part cut has to go red. And: one group of cases is taken out of the part refusal; the count of that part has to turn it red.
Live check: bash q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
