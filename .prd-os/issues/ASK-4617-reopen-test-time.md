---
id: ASK-4617-reopen-test-time
title: The reopen refusal test runs as three files beside each other
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/output/rca/rca-ask4617-pr1788-three-rounds-2026-12-26.md
  - q-system/.q-system/scripts/test/test-review-reopen-refusal.sh
  - q-system/.q-system/scripts/test/test-review-reopen-refusal-second.sh
  - q-system/.q-system/scripts/test/test-review-reopen-refusal-third.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-reopen-refusal-second.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-reopen-refusal-third.sh.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-review-reopen-refusal.sh
  - bash q-system/.q-system/scripts/test/test-review-reopen-refusal-second.sh
  - bash q-system/.q-system/scripts/test/test-review-reopen-refusal-third.sh
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/test/test-review-reopen-refusal-second.sh
  - q-system/.q-system/scripts/test/test-review-reopen-refusal-third.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-reopen-refusal-second.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-reopen-refusal-third.sh.json
run_step: "bash q-system/.q-system/scripts/test/test-review-reopen-refusal-second.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-27T07:33:33Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

The reopen refusal test runs as three files beside each other, each with about a third of the time. Scar: on GitHub test-review-reopen-refusal.sh took 43.6 to 50.8 s of its 60 s in six runs on 2026-12-26, the same state in which the worker refusal test was cut off by the clock on PR 1788. The rule: 1. The one body stays and takes the name of a part: first (the default), second or third. 2. Two small files next to it start the parts second and third, each with its own declaration. 3. All 13 checks of today run in exactly one part: 5, 4 and 4. 4. A part that ran another number of checks than it must is red. 5. An unknown part name is red, and so is a part that no file starts. No check is dropped, and no time is raised.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The reopen refusal test runs as three files beside each other, each with about a third of the time. Scar: on GitHub test-review-reopen-refusal.sh took 43.6 to 50.8 s of its 60 s in six runs on 2026-12-26, the same state in which the worker refusal test was cut off by the clock on PR 1788. The rule: 1. The one body stays and takes the name of a part: first (the default), second or third. 2. Two small files next to it start the parts second and third, each with its own declaration. 3. All 13 checks of today run in exactly one part: 5, 4 and 4. 4. A part that ran another number of checks than it must is red. 5. An unknown part name is red, and so is a part that no file starts. No check is dropped, and no time is raised.
Readers: capability-gate.py reads the declarations and starts each declared test
Writers: none, the test writes only into its own temporary folders
Callers: capability-gate.py through the declarations in expected_tests, on GitHub in validate.yml
Copies: test-linear-worker-refusal.sh is split the same way in PR 1794
Deliberate break: The reviewer answers a reopened PR with exit 0; every part has to go red. And: one pair is taken out of the part third; the count of that part has to turn it red.
Live check: bash q-system/.q-system/scripts/test/test-review-reopen-refusal-second.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
