# RCA: the stall alarm repeats, opens tickets, and nothing acts on it

**Date:** 2026-12-24
**Trigger:** ASK-7974, ASK-7996 and ASK-8004, "the queue stopped shipping", three times in 8 hours
**Surface-fix commit:** the PR of sana/ask-7974
**Structural-fix commit:** the same
Problem-class: C13
Whole fix: the alarm starts the job that repairs the cause, says a stop once, and says it again only after the queue shipped. Proof: `queue-throughput-watch.py replay` over the real night.

## What happened

`queue-throughput-watch.py` runs every 2 hours. In its life (46 runs since 2026-12-21) it filed 8 lines. On 12-24 (UTC):

| Ticket | Time | Merges in the 6h before | RED | What was behind it |
|---|---|---|---|---|
| ASK-7974 | 07:53 | 14 | yield, exit-5 on 4 tickets | rework rounds that changed no code |
| ASK-7996 | 13:57 | 7 | yield | the same, plus the 3-round cap and red CI on 2 PRs |
| ASK-8004 | 15:59 | 4 | exit-5 on 4 tickets | the 13:57 stop, still on |

`linear-alert-triage.py` held all three: "names no fault class, repo, or code path".

## Surface symptom

A ticket per alarm, each with a pointer to a log. No repair ran because of any of them.

## Surface root cause

- `new_red()` compared RED items. A stop has several items, and they cross their bars at different runs. So the 13:57 stop was news twice.
- The line named a log to read. A log is not an actor.

## Structural root cause

### Root cause #1: the alarm was built without the half that acts

type: code-defect

ASK-7755 asked for it: "it does not just file a ticket. It runs the named repair for a known cause". The script's own text said "No repair runs from here: the measured causes have no safe unattended repair". That was measured on hook parity and credit only. For the review line it was not true. `cap-ladder.py` had taken 22 of the 24 tickets that ended exit-5 or exit-2 on 12-23 and 12-24, most within two hours, and `pr-review-agent.sh` already starts that job on a cap. Nobody had linked the two.

### Root cause #2: the words were false

type: implicit-contract

"The queue stopped shipping" was said while 14, 7 and 4 merges had landed. The yield rule (added a day after the merge rule) reused the sentence of the merge rule. A false sentence teaches its reader to skip it.

### Root cause #3: two causes under one name

type: code-defect

Exit code 7 is both "CI is red" and "the review died". They have different repairs, so the class could name none.

## The class: which alarms fire, repeat and have no consumer

- In the last 7 days 535 alert shapes fired. 402 of them were only counted onto a digest ticket, which no job reads for action.
- PR 1548 (ASK-7789) ends the ticket half for every alarm: an alert becomes a log row, and a script seen on 3 days gets one standing ticket. It starts no repair. This change is the other half, for the one alarm that measures the queue's output.
- `terminal-states.json` already names the job that continues from most run ends. The repairs here are those jobs, not new ones.

## Verification

- Replay of the real logs, 05:52 to 20:10 UTC: 5 RED runs, 2 lines said (07:53 and 13:57), `com.kipi.cap-ladder` started on each RED run. The old code said three.
- So the three tickets are two stops, not three. Two runs between them, 09:55 and 11:56, were GREEN.
- Before calling it done, checked that no repair existed elsewhere: searched main for `kickstart`. `pr-review-agent.sh` starts the ladder and the dispatcher, and no alarm does.

## Contributing factors

- An alarm that opens a ticket looks consumed, because every ticket carries a "Consumer:" line.
- The test for a named repair checked only that the words "no named repair" were absent.

## Fixes shipped

- Surface fix: one line per stop, held by a level in state.json, reset when the queue ships.
- Structural fix: `REPAIR_JOB` maps each known cause to the existing job, and `act()` starts it before it speaks. The line says what was started. An unknown cause, or a job that does not start, names `linear-alert-triage.py`.

## Not covered

- GitHub starting no jobs: the logs of this alarm cannot tell it from a red test. That is item E of the same list (its own stop and restart).
- A red main is seen here only as red CI on 3 tickets in an hour. The line then names `review-outcome-watch.py`, which finds the commit.

## Action items

- [x] Start the repair, say it once. owner: sana. type: code
- [x] Replay the real stops in a test. owner: sana. type: test
- [ ] Rerun the test file after its last wording fix, and run the deliberate breaks (written, not run yet). owner: sana. type: test
- [ ] After the merge, read the next RED row in receipts.jsonl: `started` must hold rc 0. owner: sana. type: check

## Lessons

- An alarm for a known cause starts the known repair. A named log is not a consumer.
- Key a repeat on the stop, not on the symptoms that come and go inside it.
