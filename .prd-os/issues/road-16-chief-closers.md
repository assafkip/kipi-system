---
id: road-16-chief-closers
title: Chief's three ticket closers hand their proof to the close gate
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - scripts/live_close_gate.py
  - chief/linear.py
  - chief/routine_runs.py
  - bots/triage/skills/__init__.py
  - tests/test_live_close_gate.py
  - tests/test_gs_health_recovered.py
  - tests/test_triage.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q tests/test_live_close_gate.py
  - python3 -m pytest -q tests/test_gs_health_recovered.py
  - python3 -m pytest -q tests/test_triage.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-16-chief-closers.md
required_reviews: []
bypass_check: "python3 -m pytest -q tests/test_live_close_gate.py"
gate_lifecycle: regression
depends_on: [road-15-close-gate-reports]
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-18 at=2026-12-23T11:58:48Z -->

# Chief's three ticket closers hand their proof to the close gate

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 0 of 3 Chief closers write Done or Canceled themselves, and 3 of 3 hand a proof the gate accepts or refuses with a reason.

RUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.chief.livegate`, then read its log: the ticket went to prd_road.py close and Chief wrote no state.

Linear ticket: ASK-3829. Size: medium.

This one is built in the chief repository. Its paths are Chief's paths. The runner is told that repository when it is opened.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] live_close_gate.py hands over the live proof
- [ ] close_recovered in chief/linear.py, called by chief/routine_runs.py, hands over the ok from the same check
- [ ] The sleeping triage bot can no longer close a ticket
