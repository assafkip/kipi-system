---
id: road-14-one-light
title: One script turns the reviewer light green, and only with all three receipts
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/receipt-carry-approval.sh
  - q-system/.q-system/scripts/reviewer-token-lib.sh
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/review-rounds.py
  - q-system/.q-system/scripts/approved_waits.py
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - q-system/.q-system/scripts/test/test-reviewer-status-identity.sh
  - q-system/.q-system/scripts/test/test-receipt-carry-approval.sh
  - q-system/.q-system/scripts/test/test-converge.sh
  - q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - q-system/.q-system/tests/test_one_reviewer_light.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_one_reviewer_light.py.json
  - plugins/kipi-dsse/scripts/check_budget.py
  - plugins/kipi-dsse/scripts/test_check_budget.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_one_reviewer_light.py
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py
  - bash q-system/.q-system/scripts/test/test-reviewer-status-identity.sh
  - bash q-system/.q-system/scripts/test/test-receipt-carry-approval.sh
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_one_reviewer_light.py"
gate_lifecycle: regression
depends_on: [road-01-red-base, road-07-waits-on-evidence, road-13-worker-joins, road-33-deletes-read-first, road-34-sessions-join]
deliverables_count: 9
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-16 at=2026-12-23T07:07:34Z -->

# One script turns the reviewer light green, and only with all three receipts

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 20 fleet tickets in a row have three sealed receipts, and 0 green lights were posted from anywhere but prd_road.py.

The light accepts only a review that could do the job: `tools: true` on the record, or a text-only change. `road-08a-tools-fork` writes the field. Second number: 0 green lights on a code change from a record without tools.

The light lane is the one exception, and the light script checks it itself: `lane: light`, no model round on any earlier head of the PR, no risk class, no deletion found by `road-33-deletes-read-first`, and green tests on this head. Any of these missing means no green. Its verdict comes in through the same hand-over as the other five places.

A PR built in a session has its receipts from `road-34-sessions-join`. Without that issue every session PR would wait here for ever, which is why this one starts after it.

Mutants for the light lane, and each must turn a named test in `test_one_reviewer_light.py` red: (1) a light record after a model round is taken; (2) one with a deletion is taken; (3) one with a red test is taken. And one in `test_check_budget.py`: (4) a small change that deletes gets 0 adversarial reviews.

RUN step (the deployed path, output kept): Read the statuses of the next merged fleet pull request with `gh api`, and match the green one to the line prd_road.py logged for the same commit.

Linear ticket: ASK-3829. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Today four scripts can post green, at five places: the reviewer script, review-risk-lib.sh (two), receipt-carry-approval.sh and cap-ladder.py. All five hand their verdict over instead
- [ ] A test finds every post of this status from the code, so a new one fails CI
- [ ] The floor script may still post red. It can never post green
- [ ] One review record per change, with the carried approvals folded in
- [ ] review imports the verdict, sorts the findings and seals the ticket in the work folder before the light goes green
- [ ] converge.sh stops writing to the tracked receipts file
- [ ] A code change whose record does not say tools: true cannot turn green
- [ ] A light lane record turns green only on a change no model has read, with no risk class and no deletion
- [ ] In check_budget.py a change that deletes gets at least one adversarial review, whatever its size (a small one gets 0 today). The plugin finds deletion_risk.py in the repository the way it finds change-size.py. When it is not there, the answer is yes
