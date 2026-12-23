---
id: road-09-hold-writer
title: One function writes a hold, and it needs a reason, an ending and a next run
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - plugins/kipi-dsse/scripts/hold_rule.py
  - plugins/kipi-dsse/scripts/test_hold_rule.py
  - q-system/.q-system/scripts/linear-sync.py
  - q-system/.q-system/scripts/wait-has-consumer.py
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/tests/test_wait_has_consumer.py
  - q-system/.q-system/tests/test_hold_label_consumers.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_hold_rule.py
  - python3 -m pytest -q q-system/.q-system/tests/test_wait_has_consumer.py
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-09-hold-writer.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py"
gate_lifecycle: regression
depends_on: [road-03-prdos-takes-tickets, road-07-waits-on-evidence, road-30-learnings-at-close]
deliverables_count: 4
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-11 at=2026-12-23T11:58:48Z -->

# One function writes a hold, and it needs a reason, an ending and a next run

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 10 of 10 test holds missing one of the three parts are refused and 5 of 5 complete ones are written.

RUN step (the deployed path, output kept): From the pinned checkout, ask `linear-sync.py label` in its dry mode for one hold with no next run. It must refuse and name the missing part.

### A fault never lands on a ticket the worker skips

The re-review of 2026-12-22 returned a proven fault to a ticket with `needs-live-check`. `ready()` in `linear-worker.sh` skips that label, so nothing would have built the fix. `requeue` in `linear-sync.py` moves the state and leaves the labels.

`requeue` gets `--fault`. It reads the ticket's labels and looks each one up in `hold-label-consumers.json`:

- `needs-live-check` comes off. The old proof was for code that is now known to be wrong.
- `needs-scope` stays while the writer still has tries, because the writer is then the next actor and the fault text is in the comment it reads. At the writer's cap it comes off and the try count goes back to 0, because the ticket has new facts.
- `step0:already-built` comes off. The fault proves it is not built.
- `blocked:capability` stays. Its probe is the next actor.
- `owner:assaf` stays, and the comment says the fault waits for his answer.
- A label with a row marked `missing` and none of the rules above is refused, with the label named.

The label change comes first, then the state, then the comment. When the label change fails, nothing else is written and the exit is 1, so a ticket is never in Backlog with a skipped label. The comment names the script that takes it next.

Cases in `test_hold_label_consumers.py`, one per label above, plus one with two labels at once and one where the label write fails.

Linear ticket: ASK-7444. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Every script that sets a hold label goes through this function, proved by a test that lists the callers from the code
- [ ] The named script is asked whether it will take this item at its next run, not only whether it exists
- [ ] A hold whose ending has already happened is not a hold
- [ ] `requeue --fault` takes off or hands over every label the worker skips before it moves the ticket, and names the script that takes it next
