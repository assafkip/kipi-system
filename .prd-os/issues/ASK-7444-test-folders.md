---
id: ASK-7444-test-folders
title: Shell tests no longer leave their temp folders behind
status: in-progress
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_own_tmp.py.json
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/mktemp-in-tmpdir.sh
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/own_tmp.py
  - q-system/.q-system/scripts/tmpbin/mktemp
  - q-system/.q-system/scripts/test/test-apply-claude-changes.sh
  - q-system/.q-system/scripts/test/test-dispatch-pinned.sh
  - q-system/.q-system/scripts/test/test-kipi-update-build-artifacts.sh
  - q-system/.q-system/scripts/test/test-kipi-update-instance-ahead.sh
  - q-system/.q-system/scripts/test/test-kipi-update-leak-preflight.sh
  - q-system/.q-system/scripts/test/test-kipi-update-lock-wait.sh
  - q-system/.q-system/scripts/test/test-kipi-update-plugin-excludes.sh
  - q-system/.q-system/scripts/test/test-kipi-update-preservation-failure.sh
  - q-system/.q-system/scripts/test/test-kipi-update-replica-divergence-preflight.sh
  - q-system/.q-system/scripts/test/test-kipi-update-source-provenance.sh
  - q-system/.q-system/scripts/test/test-kipi-update-stale-lock.sh
  - q-system/.q-system/scripts/test/test-kipi-update-sweep-history.sh
  - q-system/.q-system/scripts/test/test-kipi-update-system-state-commit.sh
  - q-system/.q-system/scripts/test/test-kipi-update-unlanded-sync.sh
  - q-system/.q-system/scripts/test/test-kipi-update-unmanaged-instance.sh
  - q-system/.q-system/scripts/test/test-kipi-update-untrack-state.sh
  - q-system/.q-system/tests/shell-tests-without-cleanup.txt
  - q-system/.q-system/tests/test_own_tmp.py
  - test-kipi-update-preserve-scan.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_own_tmp.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_own_tmp.py.json
  - q-system/.q-system/scripts/mktemp-in-tmpdir.sh
  - q-system/.q-system/scripts/test/own_tmp.py
  - q-system/.q-system/scripts/tmpbin/mktemp
  - q-system/.q-system/tests/shell-tests-without-cleanup.txt
  - q-system/.q-system/tests/test_own_tmp.py
run_step: "bash q-system/.q-system/scripts/test/test-kipi-update-build-artifacts.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T10:50:00Z -->

# Shell tests no longer leave their temp folders behind

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

## Acceptance

A shell test that starts through own_tmp.py leaves nothing in the temp folder when it passes, fails or is stopped, and the next run removes what a killed one left. Under a fleet build and a review, mktemp makes its folders inside the run's own folder. A new shell test that calls mktemp and removes nothing fails a check.

## Work order

Outcome: A shell test that starts through own_tmp.py leaves nothing behind when it passes, fails or is stopped, and the next run removes what a killed one left.
Readers: every bash script under a fleet build or a review reads mktemp-in-tmpdir.sh through BASH_ENV, which puts tmpbin/mktemp first on PATH
Writers: own_tmp.py makes and removes TMPDIR/kipi-own/run-<pid>.*; fleet-run.sh and pr-review-agent.sh keep removing their own folders
Callers: 17 shell tests start through own_tmp.py with one line each; the 44 others are listed in shell-tests-without-cleanup.txt
Copies: kipi update carries the scripts into each instance
Deliberate break: without the one line in fleet-run.sh a shell test's folder lands outside the build's folder; each of 9 mutants turns test_own_tmp.py red
Live check: bash q-system/.q-system/scripts/test/test-kipi-update-build-artifacts.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Shell tests no longer leave their temp folders behind
