---
id: road-18-waits-rest
title: The waits that are left: one list of limits, live session marks, file level overlap
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/linear-sync.py
  - kipi-dispatch.sh
  - q-system/.q-system/scripts/stall-sweep.py
  - q-system/.q-system/scripts/lane-mark.py
  - q-system/.q-system/scripts/lane-watchdog.py
  - q-system/.q-system/tests/test_stall_sweep.py
  - q-system/.q-system/scripts/test/test-lane-mark.py
  - q-system/.q-system/scripts/test/test-lane-watchdog.sh
  - q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh
  - q-system/.q-system/scripts/test/test-dispatch-api-key-gate.sh
  - q-system/.q-system/scripts/test/test-dispatch-pacer-route.sh
  - q-system/.q-system/scripts/test/test-worker-next-actor.sh
  - q-system/.q-system/tests/test_hold_label_consumers.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
  - python3 -m pytest -q q-system/.q-system/tests/test_stall_sweep.py
  - bash q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh
  - bash q-system/.q-system/scripts/test/test-dispatch-api-key-gate.sh
  - bash q-system/.q-system/scripts/test/test-dispatch-pacer-route.sh
  - bash q-system/.q-system/scripts/test/test-lane-watchdog.sh
  - bash q-system/.q-system/scripts/test/test-worker-next-actor.sh
  - python3 q-system/.q-system/scripts/test/test-lane-mark.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-18-waits-rest.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py"
gate_lifecycle: regression
depends_on: [road-09-hold-writer, road-17-closers-and-switch]
deliverables_count: 9
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-20 at=2026-12-23T11:58:48Z -->

# The waits that are left: one list of limits, live session marks, file level overlap

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 0 held tickets lack a reason, an ending or a next run, counted on the live board from the pinned checkout.

RUN step (the deployed path, output kept): `kipi work --dry` and `stall-sweep.py` in its dry mode from the pinned checkout. Every held line names all three parts.

Linear ticket: ASK-7444. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A session mark ends when its session shows no sign of life
- [ ] The overlap check compares files, not the whole lessons folder
- [ ] The worker may rework any fleet branch that no live session holds
- [ ] stall-sweep starts the named script when that script's next run has passed. Its 24 and 72 hour clocks go
- [ ] The paused key is asked again on each pass, and the plan's usage stop never stops a Bedrock build
- [ ] A fix that frees the most held tickets goes first
- [ ] The code for the old ready limit is deleted
- [ ] The critical list holds only tickets in work, and each has an end date. It has about 400 today, so it separates nothing. The sweep drops a closed ticket through focus_add.py, the list's one writer
- [ ] A limit has one home. A test finds copies in other files
