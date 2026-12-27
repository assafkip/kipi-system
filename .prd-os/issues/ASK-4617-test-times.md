---
id: ASK-4617-test-times
title: The recorded test times refresh themselves from GitHub
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/gate_parts.py
  - q-system/.q-system/scripts/capability-gate.py
  - q-system/.q-system/scripts/test_gate_parts.py
  - q-system/.q-system/test-seconds.json
  - .github/workflows/validate.yml
  - .github/workflows/gates.yml
  - q-system/.q-system/tests/test_gates_workflow.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_gate_parts.py
  - python3 -m pytest -q q-system/.q-system/tests/test_gates_workflow.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 q-system/.q-system/scripts/gate_parts.py times --help"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-27T07:31:04Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

The recorded test times refresh themselves from GitHub. Scar: test-seconds.json was typed once on 2026-12-23 and nothing ever wrote it again; on 2026-12-26 it still said 8.0 s for a test that took 40 to 60 s, so the check gave it the bare 60 s and PR 1788 went red by the clock. The rule: 1. The plan job on GitHub reads the times of the last 8 runs on main from their tests-ran records; per test the longest green time wins over the stored file. 2. Only records of the branch main of this repo count, and only rows that ran green. 3. The plan carries the times to every part, so all parts use the same ones. 4. When no record can be read the stored file is used and GitHub shows a warning. 5. A test with no recorded time, and a test that used more than 70 percent of its time, are shown as a warning on the run. 6. The same command writes the stored file again; this change brings it up to date.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The recorded test times refresh themselves from GitHub. Scar: test-seconds.json was typed once on 2026-12-23 and nothing ever wrote it again; on 2026-12-26 it still said 8.0 s for a test that took 40 to 60 s, so the check gave it the bare 60 s and PR 1788 went red by the clock. The rule: 1. The plan job on GitHub reads the times of the last 8 runs on main from their tests-ran records; per test the longest green time wins over the stored file. 2. Only records of the branch main of this repo count, and only rows that ran green. 3. The plan carries the times to every part, so all parts use the same ones. 4. When no record can be read the stored file is used and GitHub shows a warning. 5. A test with no recorded time, and a test that used more than 70 percent of its time, are shown as a warning on the run. 6. The same command writes the stored file again; this change brings it up to date.
Readers: gate_parts.read_seconds is the only reader; capability-gate.py run_tests and gate_parts.py divide and write_plan use it
Writers: none until now, the file was typed by hand in PR 1557 and PR 1576; gate_parts.py times becomes the one writer
Callers: .github/workflows/validate.yml runs capability-gate.py --plan-out in the job plan and gate_parts.py run in the job tests
Copies: review-ci-state.py reads the same tests-ran records for one commit; it reads no limits
Deliberate break: A record of a branch other than main counts; a new test has to go red. And: a row that was cut off by the clock counts as a time; a new test has to go red.
Live check: python3 q-system/.q-system/scripts/gate_parts.py times --help

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
