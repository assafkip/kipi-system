---
id: road-13-worker-joins
title: The fleet worker opens and verifies every ticket through the road commands
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/test/test-worker-build-route.sh
  - q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
  - q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
  - q-system/.q-system/scripts/test/test-worker-road-calls.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-road-calls.sh.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-road-calls.sh
  - bash q-system/.q-system/scripts/test/test-worker-build-route.sh
  - bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
  - bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-13-worker-joins.md
required_reviews: []
bypass_check: "bash q-system/.q-system/scripts/test/test-worker-road-calls.sh"
gate_lifecycle: regression
depends_on: [road-08a-tools-fork, road-08b-cap-keeps-the-work, road-10-pick-asks-classes, road-12-road-commands, road-35-builder-scratch, road-36-done-answers-the-open-finding, road-36b-builders-get-the-finding]
deliverables_count: 5
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-15 at=2026-12-23T11:58:48Z -->

> **REPLACED on 2026-12-28 by steps R3 and R4 of the plan of 2026-12-27. Do not build this issue.**
> R3 makes the worker open and verify. R4 makes it seal before auto merge. The 20 tickets in a row are no longer a condition. The proof set of the plan is.
> The status above still says open, because the merge check knows no word for replaced. The text below is history.
> See "Sixth amendment" in `.prd-os/prds/prd-one-road-2026-12-23.md`.

# The fleet worker opens and verifies every ticket through the road commands

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 20 fleet tickets in a row have an opened and a verified receipt made by code (0 of 403 today).

RUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.dispatch`, then read the receipts folder for the ticket it built: two receipts, both for the commit that was pushed.

Linear ticket: ASK-3829. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The worker calls open before the build and verify after the commit, before the push
- [ ] One prompt for all three builders: edit files, run the ticket's test, stop. Code commits
- [ ] The build record names the model that built it
- [ ] Edits set aside after a refused commit are put back for the next try
- [ ] The same model gets the exact error once, then the next model, then the ladder. A mismatch at open costs no attempt
