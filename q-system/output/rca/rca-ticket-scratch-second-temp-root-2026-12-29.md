# RCA: 5 GB of ticket folders lay in a temp folder the rule for them did not look in

**Date:** 2026-12-29
**Trigger:** free disk touched 5.0 GB and stopped an agent, with ten idle folders of one ticket (5 GB) in the per-user temp folder
**Surface-fix commit:** order ASK-3829-disk-ticket-scratch, branch sana/ask-3829-disk-ticket-scratch
**Structural-fix commit:** not built yet, see the action items
**Ticket:** ASK-3829

Problem-class: C15
Whole fix: each run of the cleaner writes, for each temp root, how many MB lie in folders that no rule matches, and a number over a set limit becomes a ticket, so a place or a name nobody listed shows up before the disk is low. The live number: MB no rule matches in the per-user temp folder, 6,828 on main and 2,025 with this change on 2026-12-29.

## What happened

A Mac has two shared temp places: `/private/tmp` and a per-user folder, `{TMP}/T`. The rule `systmp-ticket-scratch` takes idle folders named after a ticket. It was built on 2026-12-22 from a census of `/private/tmp` and got that one place. Builds that call `mktemp` or `mkdtemp` with a ticket prefix write to the other one.

## Surface symptom

- Ten folders of ticket ASK-7261, about 530 MB each, idle since 2026-12-26 and 2026-12-27.
- A dry run of the rule on main named none of them.

## Surface root cause

`Rule("systmp-ticket-scratch", ["{SYSTMP}"], ...)` lists one parent. The name pattern `TICKET_SCRATCH_RE` matches all ten names, so the place was the only thing missing.

## Structural root cause

### Root cause #1: a rule's places come from the incident that made it
type: code-defect

Each rule lists the places and names seen on the day it was written. `systmp-pytest` was widened to the per-user folder later, and its neighbour with the same terms was not. Keep is the safe default, so a miss makes no sound.

### Root cause #2: nothing counts what no rule looks at
type: missing-monitor

The log has a line for each folder a rule kept or took. A folder that no rule matches has no line at all. The first signal is a full disk, days later.

## Is the whole fix already built?

No. Searched `disk_janitor.py` and `disk_dips.py` on origin/main for "no rule", "unmatched", "uncovered", "census of" and "grown_scratch". Found `grown_scratch`, which names the one scratch folder that grew most in 30 minutes, and nothing that counts unmatched folders. Control term: "no rule" does match two comments in the cleaner.

## Verification

- Ran the three new cases on the unchanged rule, got `3 failed`; with the change the whole file gives `167 passed`.
- Ran a dry run on the real folders: main names 0 of the ten, the change names all ten, 5,027 MB, and saves at most 0.36 MB of each.
- **Known-answer case:** the same dry run on main did name an idle ticket folder in `/private/tmp` (`ask7251-basetemp-tidy2`), so the zero is about the place, not a dead rule.
- Ran an isolated `--apply` with a real `tail -f` on one folder: that folder stayed as `skip-live` and went after the process ended. A folder with a `.env` kept it.
- Ran a read-only count of folders no rule matches: 6,828 MB on main, 2,025 MB with the change.

## Contributing factors

- The rule's name says `systmp`, so a reader does not expect it to answer for the other place.
- The floor job runs every rule under low disk and still freed nothing here, and its log did not say why.

## Recurrence

- `rca-cleanup-misses-trees-2026-12-22.md`: its fix was to take what is considered from a record that knows. Scratch folders have no such record, so they stayed on lists of places and names.
- `rca-temp-folders-by-shape-2026-12-24.md`: same list problem for shapes. It left the unmatched rest uncounted.
- `rca-janitor-lists-what-is-unsafe-2026-12-22.md`: replaced the lists of what is unsafe to delete with a proof. The lists of where to look were not part of it.

## Fixes shipped

- Surface fix: `systmp-ticket-scratch` lists `{SYSTMP}` and `{TMP}/T`, with the same age, gate and proof.
- Structural fix: not in this change. The order allowed this one rule only, and the spillover list refused the entry because it names a file of this PR. The action items below hold it, and the lead of ASK-3829 decides who builds it.

## Action items

- [ ] Write the MB that no rule matches, per temp root, in the cleaner's run summary and file a ticket over a limit. Owner: Sana. Type: monitor
- [ ] Look at the 2,025 MB still unmatched in the per-user temp folder and name an owner per prefix. Owner: Sana. Type: process

## Lessons

- A cleaner has to say what it did not look at, not only what it kept.
- When one rule gets a second place, check its neighbours on the same terms.
