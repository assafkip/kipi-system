---
id: road-05-test-selection
title: Every test can be chosen by the checks, and shell scripts are parsed by the Mac's own bash
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/verify.sh
  - q-system/.q-system/verify_select.py
  - q-system/.q-system/scripts/capability-gate.py
  - q-system/.q-system/scripts/gates-red-filer.py
  - q-system/.q-system/tests/test_verify_select_readers.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_verify_select_readers.py.json
  - q-system/.q-system/tests/test_gates_red_filer.py
  - q-system/.q-system/tests/test_every_test_is_selectable.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_every_test_is_selectable.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_verify_select_readers.py
  - python3 -m pytest -q q-system/.q-system/tests/test_gates_red_filer.py
  - python3 -m pytest -q q-system/.q-system/tests/test_every_test_is_selectable.py
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_every_test_is_selectable.py"
gate_lifecycle: regression
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-7 at=2026-12-23T00:34:18Z -->

# Every test can be chosen by the checks, and shell scripts are parsed by the Mac's own bash

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 0 test files under q-system/.q-system/tests cannot be chosen (102 of 180 on 2026-12-21), and 0 tracked shell scripts fail to parse with /bin/bash.

RUN step (the deployed path, output kept): On a scratch branch, touch linear-dor-drafter.py and run `python3 q-system/.q-system/scripts/capability-gate.py --check-only --diff-base origin/main`. The output must name test_lean_call.py. Record the seconds before and after.

Linear ticket: ASK-7804. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A test file in the tests folder counts as declared by default, so the next new file cannot be missed
- [ ] verify.sh parses scripts with /bin/bash
- [ ] A test that flickers on main gets one ticket through the existing door, never a rerun
