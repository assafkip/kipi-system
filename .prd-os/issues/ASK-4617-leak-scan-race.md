---
id: ASK-4617-leak-scan-race
title: The leak scan is not refused by a file the updater never copies
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/propagation-leak-gate.py
  - q-system/.q-system/scripts/test/test-propagation-leak-sources.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test/test-propagation-leak-sources.py
  - python3 -m pytest -q q-system/.q-system/scripts/test/test-propagation-leak-baseline.py
required_reviews: []
work_order: stated
run_step: "python3 -m pytest -q q-system/.q-system/scripts/test/test-propagation-leak-baseline.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-28T17:45:29Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

The leak scan of the sources that the fleet updater copies is not refused when a neighbour program writes a file that the updater never copies. Scar: PR 1795 went red on 2026-12-27 on test_committed_baseline_file_is_armed_and_self_consistent with PropagationSourceRefused, the set of sources propagation copies changed during the scan. The digest of the set also holds the names that the rsync filter leaves out, so a __pycache__ folder that another test makes under plugins during the scan counts as a changed source. The rule: 1. A folder or file that the rsync filter leaves out (__pycache__, .venv, .pytest_cache, .pyc, .env, .env.*) does not count in the digest. 2. A source that is copied and is added, changed or gone during the scan is refused as before. 3. What is left out for another reason still counts.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The leak scan of the sources that the fleet updater copies is not refused when a neighbour program writes a file that the updater never copies. Scar: PR 1795 went red on 2026-12-27 on test_committed_baseline_file_is_armed_and_self_consistent with PropagationSourceRefused, the set of sources propagation copies changed during the scan. The digest of the set also holds the names that the rsync filter leaves out, so a __pycache__ folder that another test makes under plugins during the scan counts as a changed source. The rule: 1. A folder or file that the rsync filter leaves out (__pycache__, .venv, .pytest_cache, .pyc, .env, .env.*) does not count in the digest. 2. A source that is copied and is added, changed or gone during the scan is refused as before. 3. What is left out for another reason still counts.
Readers: the fleet updater runs the gate before it copies, both test files run the scan
Writers: none, the digest lives in memory for one scan
Callers: kipi-update.sh
Copies: the checkout the jobs run
Deliberate break: The digest holds the left out names again; the new test has to go red.
Live check: python3 -m pytest -q q-system/.q-system/scripts/test/test-propagation-leak-baseline.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
