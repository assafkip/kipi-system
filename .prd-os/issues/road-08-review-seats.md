---
id: road-08-review-seats
title: The reviewer is never the builder's family, and a review ends on green checks with no critical finding
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/model_route.py
  - q-system/.q-system/model-routing.json
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/tests/test_model_routing.py
  - q-system/.q-system/scripts/test/test-review-chain.sh
  - q-system/.q-system/scripts/test/test-review-later-round-scope.sh
  - q-system/.q-system/tests/test_reviewer_family.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_reviewer_family.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_model_routing.py
  - python3 -m pytest -q q-system/.q-system/tests/test_reviewer_family.py
  - bash q-system/.q-system/scripts/test/test-review-chain.sh
  - bash q-system/.q-system/scripts/test/test-review-later-round-scope.sh
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_reviewer_family.py"
gate_lifecycle: regression
deliverables_count: 7
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-10 at=2026-12-23T00:34:18Z -->

# The reviewer is never the builder's family, and a review ends on green checks with no critical finding

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 0 of 20 replayed reviews use the builder's family, and a dead seat is skipped in under 60 seconds.

RUN step (the deployed path, output kept): From the pinned checkout, run the reviewer in its dry mode on one merged Ergo build and one merged Kimi build. Keep the seat each one picked.

Linear ticket: ASK-7844. Size: large.

Starts after: Waits for 1452 (model-routing.json) and 1488 (pr-review-agent.sh).

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Each seat has a family in the routing table, and the builder's name is read from the build record
- [ ] When every other family is out: low risk goes to the last seat and is marked degraded, high risk is held with a reason, an ending and a next run
- [ ] Every round starts in a fresh context. Rounds two and three read only the new commits
- [ ] The round ends as approved when the checks are green and no critical finding is open. Three rounds stays the limit
- [ ] A seat with no tools may not raise a major finding, because it cannot run its own claim
- [ ] A disputed finding has an exit: a test drives the finding's own input through the changed code, and the next round reads that result
- [ ] Cheap reviewers of another family are not counted as a safety measure
