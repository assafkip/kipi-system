---
id: road-25-every-change-has-an-actor
title: Every open pull request has a script that acts on it next, one from an outsider too
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
required_reviews: []
bypass_check: "python3 q-system/.q-system/scripts/test/test-pr-owner.py"
gate_lifecycle: regression
depends_on: [road-07-waits-on-evidence]
deliverables_count: 2
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-26 at=2026-12-23T00:34:18Z -->

# Every open pull request has a script that acts on it next, one from an outsider too

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 0 open changes in the fleet repositories lack a next actor. 1090 has had none since 2026-12-11.

RUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.pr-owner`, then read pr-owner.log: one line per open change, each with a script and a time.

Linear ticket: ASK-7444. Size: small.

Added from the second addendum to the design. It was split from road-18 because it is a separate job.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] An unknown author or branch name gets the read and decide step, never a skip
- [ ] The lane that builds this reads 1090 and decides it
