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
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-25-every-change-has-an-actor.md
required_reviews: []
bypass_check: "python3 q-system/.q-system/scripts/test/test-pr-owner.py"
gate_lifecycle: regression
depends_on: [road-07-waits-on-evidence]
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-26 at=2026-12-23T11:58:48Z -->

# Every open pull request has a script that acts on it next, one from an outsider too

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 0 open changes in the fleet repositories lack a next actor, and every named actor takes the change when it is asked. 1090 has had none since 2026-12-11.

RUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.pr-owner`, then read pr-owner.log: one line per open change, each with a script and a time.

### No circle of next actors

For one head, the named next actor must accept the item when asked. The ladder, the worker and `pr-owner.py` may not name each other in a circle.

It happened in the consulting repository and here. The ladder gave a change a round and named the reviewer, the reviewer refused it, the worker logged that the ladder or `pr-owner.py` moves it, and nothing moved it. The other four parts of that study belong to `road-08b-cap-keeps-the-work`.

- Before `pr-owner.py` writes a next actor it asks that actor, with its own dry question, whether it would take this head now. A no is written with its reason, and the next one is asked.
- When all of them say no, the change is a circle. `pr-owner.py` takes the read and decide step itself, in the same run.
- Replay at the recorded heads: consulting 1068, 1095 and 1096, and kipi-system 1432 and 1452. Each gets one actor that accepts.

Two mutants: (1) an actor that refuses is still written; (2) a round of refusals ends with no action.

Linear ticket: ASK-7444. Size: small.

Added from the second addendum to the design. It was split from road-18 because it is a separate job.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] An unknown author or branch name gets the read and decide step, never a skip
- [ ] The lane that builds this reads 1090 and decides it
- [ ] The next actor in the log has said yes for that head. When all refuse, the same run takes the read and decide step
