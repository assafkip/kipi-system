---
id: ASK-3829-slow-tests
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_issue_runner_verifiable_green.py.json
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_prd_road.py.json
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_ticket_passes.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-kipi-update-post-sync-step.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-cap-confirm-delta.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-delta-round.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-large-pr-local-diff.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-reopen-refused.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-round-cap.sh.json
  - q-system/.q-system/scripts/test_change_size.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py
  - python3 q-system/.q-system/scripts/covers-lint.py --repo-root .
required_reviews: []
work_order: stated
run_step: "on main, one push whose plan leaves such a test out and one push whose plan runs it, read from the tests-ran record"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T23:09:57Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The slowest always-run tests whose coverage is measured say in their capability declaration what they cover (`covers`), so change-size.py picks them when one of those files changes and leaves them out otherwise. No new mechanism, no test deleted, no selection rule changed. A test that copies the whole tree or reads git history of the checkout stays always-run.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The slowest always-run tests whose coverage is measured say in their capability declaration what they cover (`covers`), so change-size.py picks them when one of those files changes and leaves them out otherwise. No new mechanism, no test deleted, no selection rule changed. A test that copies the whole tree or reads git history of the checkout stays always-run.
Readers: searched `covers`, `scans_the_tree`, `always` and then `selected_tests`, `diff-base`, `gates-red`; found change-size.py plan() as the one selector, capability-gate.py --diff-base as its caller from validate.yml, gate_parts.py that only divides, covers-lint.py, and gates.yml as the full nightly net with gates-red-filer.py; missing: the declarations of the slow tests
Writers: the expected_tests fragments, by hand, from traces on GitHub runners
Callers: validate.yml plan job, on pull requests and on pushes to main
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: one covered library is taken out of a declaration: the case that changes that library goes red
Live check: on main, one push whose plan leaves such a test out and one push whose plan runs it, read from the tests-ran record

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T23:24:28Z
Reason: the cap-ladder tests are left out: their scripts name half the fleet, so what they cover is not certain; three tests that close take their place

Before:
- allowed_files: ['q-system/.q-system/capability/expected_tests/gates__rule-gate__test_install_rule_gate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cap_keeps_the_work.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-large-pr-local-diff.sh.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_ticket_passes.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_unread_read.py.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_prd_road.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-kipi-update-post-sync-step.sh.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-round-cap.sh.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-reopen-refused.sh.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cap_states.py.json', 'q-system/.q-system/scripts/test_change_size.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py', 'python3 q-system/.q-system/scripts/covers-lint.py --repo-root .']
- disallowed_files: []
- run_step: on main, one push whose plan leaves such a test out and one push whose plan runs it, read from the tests-ran record

After:
- allowed_files: ['q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_issue_runner_verifiable_green.py.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_prd_road.py.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_ticket_passes.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-kipi-update-post-sync-step.sh.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-cap-confirm-delta.sh.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-delta-round.sh.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-large-pr-local-diff.sh.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-reopen-refused.sh.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-round-cap.sh.json', 'q-system/.q-system/scripts/test_change_size.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py', 'python3 q-system/.q-system/scripts/covers-lint.py --repo-root .']
- disallowed_files: []
- run_step: on main, one push whose plan leaves such a test out and one push whose plan runs it, read from the tests-ran record
