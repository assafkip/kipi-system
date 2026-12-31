---
id: ASK-3829-slow-tests-guard
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-kipi-update-post-sync-step.sh.json
  - q-system/.q-system/scripts/test_change_size.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py
  - python3 q-system/.q-system/scripts/covers-lint.py --repo-root .
required_reviews: []
work_order: stated
run_step: "on main, one push whose plan leaves such a test out and one push whose plan runs it, read from the tests-ran record"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T00:32:23Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The check on the coverage lists also goes red when a covered test helper or data file uses a neighbour that is not in the list, because change-size.py takes no step out for those. The two neighbours it finds today, .mcp.json and instance-registry.json, are in the list of test-kipi-update-post-sync-step.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The check on the coverage lists also goes red when a covered test helper or data file uses a neighbour that is not in the list, because change-size.py takes no step out for those. The two neighbours it finds today, .mcp.json and instance-registry.json, are in the list of test-kipi-update-post-sync-step.sh.
Readers: searched `covers`, `mentions`, `is_code`, `one hop`; found the check test_a_slow_test_runs_when_what_it_reaches_changes from PR 1961, and change-size.py mentions() and is_code() that it calls; missing: the case of a covered file that the picker takes no step out for
Writers: the expected_tests fragments, by hand, from traces on GitHub runners
Callers: validate.yml plan job, on pull requests and on pushes to main
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: instance-registry.json is taken out of the list: the check goes red
Live check: on main, one push whose plan leaves such a test out and one push whose plan runs it, read from the tests-ran record

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
