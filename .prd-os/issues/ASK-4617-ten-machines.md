---
id: ASK-4617-ten-machines
title: GitHub runs the picked tests on up to ten machines
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/gate_parts.py
  - q-system/.q-system/scripts/test_gate_parts.py
  - .github/workflows/validate.yml
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_gate_parts.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/scripts/test_gate_parts.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-28T17:08:20Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

GitHub runs the picked tests on up to ten machines instead of four. Measured 2026-12-28 on the last 20 green pull request runs of validate: 11.7 minutes in the middle, 7.8 to 15.8, because each of the four machines had 9.6 to 13.1 minutes of tests while the aim is four minutes. The rule: 1. A pick of 45 minutes of work is split in ten parts, and every picked test is in exactly one part. 2. A pick that needs fewer machines still takes fewer: one for a small pick, three for three machines' share. 3. No other file states the old number.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: GitHub runs the picked tests on up to ten machines instead of four. Measured 2026-12-28 on the last 20 green pull request runs of validate: 11.7 minutes in the middle, 7.8 to 15.8, because each of the four machines had 9.6 to 13.1 minutes of tests while the aim is four minutes. The rule: 1. A pick of 45 minutes of work is split in ten parts, and every picked test is in exactly one part. 2. A pick that needs fewer machines still takes fewer: one for a small pick, three for three machines' share. 3. No other file states the old number.
Readers: validate.yml job tests builds its matrix from the parts the job plan prints; job validate joins every part of the plan
Writers: gate_parts.py divide is the only place that decides the number of parts
Callers: capability-gate.py --plan-out calls write_plan, on GitHub in validate.yml job plan
Copies: none found
Deliberate break: MAX_PARTS goes back to 4; the 45 minute case has to go red.
Live check: python3 -m pytest -q q-system/.q-system/scripts/test_gate_parts.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
