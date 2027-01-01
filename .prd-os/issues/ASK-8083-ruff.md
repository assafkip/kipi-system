---
id: ASK-8083-ruff
title: A cloud session has the deletion guard on, and its commit check judges only what a change adds
status: in-progress
priority: p1
parent_prd: linear:ASK-8083
allowed_files:
  - q-system/.q-system/verify.sh
  - q-system/.q-system/scripts/ruff_added.py
  - q-system/.q-system/tests/test_verify_ruff_added.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_verify_ruff_added.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_verify_ruff_added.py
required_reviews: []
work_order: stated
run_step: "in a cloud session of kipi-system started from main, where ruff is installed, a normal commit passes the commit check"
serves: "One kipi-system change went from start to merged in a cloud session, with the deletion guard on and the commit check working there."
still_open: "the deletion guard is part 1 (order ASK-8083-guard, PR 1990); this order is the commit check, and the line is true only when both work in a cloud session"
---
<!-- generated-by: prd_split.py prd=linear:ASK-8083 finding=linear-dor at=2027-01-01T00:13:26Z -->

# A cloud session has the deletion guard on, and its commit check judges only what a change adds

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8083`

## Acceptance

Where ruff is installed, as in a cloud session, the commit check refuses a change for the ruff findings it adds and not for the findings main already had. A full run still fails on every finding. Part 2 of ASK-8083; code reused from PR 1747.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Where ruff is installed, as in a cloud session, the commit check refuses a change for the ruff findings it adds and not for the findings main already had. A full run still fails on every finding. Part 2 of ASK-8083; code reused from PR 1747.
Readers: searched ruff, ruff check, lint added lines on origin/main; found q-system/.q-system/verify.sh (runs ruff check over the whole tree when ruff is installed) and PR 1747 (this code, in one change that was too large); missing: nothing compares a change with its base, so a cloud session, whose image ships ruff, refused every commit for 7,767 old findings
Writers: none; ruff_added.py only reads the tree and the base commit
Callers: verify.sh, started by the lefthook commit check with --staged, by hand with --changed, and as the full run
Copies: verify.sh and the scripts folder go to the 13 projects through the nightly sync
Deliberate break: make had.get(code, 0) return a large number, so nothing counts as added: the tests for a new file and for one more finding have to go red
Live check: in a cloud session of kipi-system started from main, where ruff is installed, a normal commit passes the commit check

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A cloud session has the deletion guard on, and its commit check judges only what a change adds
