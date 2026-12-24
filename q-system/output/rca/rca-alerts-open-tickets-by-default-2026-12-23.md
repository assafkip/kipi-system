# RCA: alerts keep opening tickets after nine fixes that were meant to stop them

**Date:** 2026-12-23
**Trigger:** the founder, by voice, about 1:01 PM PT: "Didn't we remove the opening new tickets for alerts because they're useless?"
**Surface-fix commit:** pending
**Structural-fix commit:** pending
Problem-class: C08
Whole fix: An alert opens no ticket by default. One function, `ticket_decision()` in `exec_ticket_gate.py`, answers for every door, and only security, data loss, a red main and one standing ticket per broken job pass it. Proof: tickets opened by alerts per hour after deploy, read from Linear, and `kipi useless-tickets`.

## What happened

- He had ruled on 2026-12-21 and 2026-12-22 that useless tickets must stop. He believed it was done.
- On 2026-12-23, midnight to 1 PM PT, 38 tickets were created. All 38 were opened by scripts, and 33 were still open.
- The queue stood at 314 open: 285, plus 29 that triage had labelled `triage:held`, "not executable as written".
- Expected: an alert is a log line and an automated action. A ticket is work a person or an agent decided on.

## Surface symptom

Three of the day's titles, as filed:

```
ASK-7919 [ask-content-engine-0a88d5ff] delivery reconciler: podcast: newest delivery marker is 42.5h old (> 30h)
ASK-7936 chief-bot:chief.chief-jobs:3a5b4324: Lifeguard: chief client_ask did not land by 08:00 (scheduled 07:00).
ASK-7935 [ask-content-engine-8b51e3e3] live-tree-watch RED: file kipi-system/instance-registry.json was written by a job
```

## Surface root cause

`no_builder_target()` in `alert-to-linear.py`, the newest filter, refused a line only when it named nothing a builder could change and no script had raised it. A script raises every alert. The search for the script nearly always found one, so the filter said yes to nearly every line.

## Structural root cause

### Root cause #1: the default was "file", and every fix added one more exception to it

type: implicit-contract

- 28 PRs match this class. The nine merged ones named in this ticket each taught a door one more shape to refuse: a disk level, a usage limit, a recovery, a report, a line that names no file.
- None changed what happens to a line nobody had thought of. That line filed.
- Replay of the week since 2026-12-16: 327 of 820 new tickets were alerts. They came from 184 different subjects, and 139 of those subjects were seen on one day only. No list of shapes keeps up with that.

### Root cause #2: the rule lived in some doors and not in others

type: code-defect

- `fleet-health-daily.py`, `stall-sweep.py`, `linear-dor-drafter.py` and Chief's cloud health check opened tickets without asking the no-builder question.
- PR #1445 let an alert that was only digested on day one open its own ticket on a later day.
- `linear-alert-triage.py` made the same judgment at 2:30 AM, hours after the ticket existed, and labelled it `triage:held`. Nothing then ended a hold.

### Root cause #3: an instance runs its own copy of the door until its next sync

type: process

- The content runners' copy was 10 days old on 2026-12-23. It opened 8 of the 38 tickets under rules that main had already replaced.
- A merged fix reads as done on the board while the old copy keeps filing.

### Root cause #4: no test asked for the outcome

type: missing-test

- The suites proved that one named line was refused and that a "real failure" still filed. The second half pinned the wrong default in place.
- PR #1479 had the right idea, one function named `ticket_decision`. It still filed every line that named code, and it was closed with one major open.

## Verification

- Before, on origin/main aa7e02c6e: `tests/test_alert_opens_no_ticket.py` cannot find `ticket_decision`, and `file_alert()` creates a ticket for each of the six lines of the day in that file.
- After, on this branch: `python3 -m pytest -q q-system/.q-system/tests/test_alert_opens_no_ticket.py` gave `51 passed`.
- 135 older tests went red when the default changed. Each one asserted "this alert files". They now test what happens after a line is admitted, through `tests/alert_door_double.py`, or they assert the log row.
- Week replay through the new function: of 327 alert tickets, 311 would be a log row and 16 would file (14 red main, 2 security). Four of the first run's 16 were stall lines that quote another ticket's title, "main is red". Quoted text is no longer read.
- Is the fix already built? Searched origin/main for `ticket_decision`, `alert_rule` and `ALERTLOG`: 0 hits in kipi-system. Control term `no_builder_target`: 9 files. Chief's `ticket_rule.py` already calls `ticket_decision` by name through its pinned checkout, so that half was built and waiting for this one.
- The numbers from the deployed copies are in ASK-7789, because they exist only after the merge.

## Contributing factors

- The fleet's own counter of useless tickets read refused lines. A line that filed was not in it.
- A script name was treated as proof of a fixable defect.
- `triage:held` had a refuser and no consumer (`hold-label-consumers.json` said so, with ASK-4014 as the open gap).

## Fixes shipped

- Surface fix: `no_builder_target()` and its emitter map are deleted. The new default makes them unreachable for an alert.
- Structural fix:
  - `ticket_decision()` answers inside `consumer_verdict()`, which `ensure()` (every script door) and the hook on the hand door already call. A new door cannot skip it: `test_every_registered_create_path_runs_the_check` fails on a filer that does not call the gate, and `test_ticket_producers.py` fails on an `issueCreate` with no registry row.
  - `ensure()` writes the ledger row itself, so no door can refuse in silence.
  - A script or job whose alerts come back on 3 different days gets one standing ticket, updated in place. `close_quiet()` closes it after 7 quiet days that the ledger can prove.
  - `stall-sweep.py` asks the same question about every open ticket each hour. An old instance copy costs an hour, not a queue.
  - A hold ends: re-tested each night, canceled with its cause after 7 days.

## Recurrence

- rca-ask7789-ticket-rule-three-rounds-2026-12-22.md: action "one shared decision asked at every door" failed because PR #1479 kept the default at "file" for any line that names code, and it did not merge.
- rca-queue-does-not-drain-2026-12-21.md: its intake actions failed because each one named shapes to refuse and left the default alone.

- rca-pr-owner-three-rounds-2026-11-08.md: its action "pr-owner records it filed only when the sink's stdout names a ticket" worked and still holds. It did not fail. It is a reader this change could have broken: a logged alert named no ticket, so pr-owner would have asked again every hour. `ticket_named()` now names the ledger.
  Its second action "test-pr-owner.py drives the real slack-notify.sh and alert-to-linear.py main() and the real cap-ladder.py ladder_owns()" also held: it tests how pr-owner reads each sink, and the default it reads was still "file", so it had no reason to go red here.

## Action items

- [ ] Merge the kipi-system PR and prove the pinned job checkouts run it. Owner: Sana. Type: code
- [ ] Merge the Chief PR, so a refused line ends there as a log row and is not retried. Owner: Sana. Type: code
- [ ] Replay every open script-opened ticket and cancel what the rule refuses, count before and after. Owner: Sana. Type: process
- [ ] Bring the instance copies of the door up to date at the next approved sync. Until then the hourly cleanup covers them. Owner: Sana. Type: process

## Lessons

- When the same class comes back, read the default, not the list of exceptions.
- A test that says "the real one still files" can hold the defect in place.
- A line that quotes another line is not that line.
- A fix in the skeleton is not a fix in an instance until the sync runs.
