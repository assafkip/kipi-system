# RCA: the same tickets are started again and again in one night

**Date:** 2026-12-24
**Trigger:** the night of 12-23, 10 PM to 8 AM PT: 129 builder starts on 55 tickets, 2.35 per ticket. ASK-7962 and ASK-7912 seven times, ASK-7898 six.
**Surface-fix commit:** the commit that adds this file
**Structural-fix commit:** the commit that adds this file
**Measured with:** `python3 q-system/.q-system/scripts/starts_per_ticket.py --since 2026-12-24T06:00Z --until 2026-12-24T16:00Z --detail` (about 3 seconds)

A start is the worker's line `start ASK-n on <branch>`: one builder run. A second round inside one converge run is a start too.

## What happened

74 of the 129 starts were repeats. By what the ticket had got since its last start:

| Since the last start | Repeats | A real change? |
|---|---|---|
| a new review with REQUEST CHANGES | 41 | yes |
| a red check handed back by the redrive | 9 | yes |
| the runner had not answered, and has since | 4 | yes |
| work saved at the time limit, no PR yet | 3 | yes |
| an approval that a push or main then moved past | 2 | yes |
| a conflict with main; a ticket re-scoped | 2 | yes |
| a push of its own that nobody had reviewed | 6 | **no** |
| nothing, after a hold for the second runner that ended while it still had no credit | 4 | **no** |
| nothing at all | 2 | **no** |
| the runner had not answered, and still had not | 1 | **no** |

So 13 repeats had no reason. **The other 61 had one, and that is why the pick alone cannot bring the night to 1.3.** 41 of them are the review loop: the builder pushes, the reviewer finds something new, the builder goes again. Read by hand for PR #1668 (ASK-7898): four reviews in a row, each with different findings.

The rule stops 8 of the 13. The other 5 it lets through on purpose, with the reason named: the 4 after a hold get one more run and then go to the ladder, and a halted ticket is the one that asks the runner again.

## Surface symptom

ASK-7743, three times. Each run ended the same way, and nothing on the ticket was different when it started again:

```
06:42 start ASK-7743 ... BLOCKED on a missing capability ... NOT done and is NOT held: ... it returns to the pool
07:46 start ASK-7743 ... BLOCKED on a missing capability ... NOT done and is NOT held: ... it returns to the pool
09:22 start ASK-7743 ...
```

## Surface root cause

Each group had code that should have stopped it.

| Group | Code that should have stopped it | Why it did not |
|---|---|---|
| Refused for a capability, back in the pool (5) | `codex_outage_noted` holds the ticket while the second runner is down | The hold hangs on one claim for the whole machine. Any answer of the second runner for any ticket releases it, and nothing asks whether THIS ticket's refusal still stands |
| An unread push (6) | `next_actor` sends a head without a review to the reviewer | Only at the review cap. Below it, `rework_gate` answers a REQUEST CHANGES before it compares the heads, so 5 of the 6 were a second rework on findings already answered. The sixth was a "drift round": a builder run whose only use is the review after it |
| Nothing changed on an open PR (1, ASK-7962 10:41) | converge stops when a round "changed no code and drew the same verdict" | It compares a round with the round before it, so the first empty round is always followed by a second build |
| Runner still down (1) | the machine halt | It ends the run and charges nothing. The next tick picks the ticket again and does not ask whether any runner has answered |

## Structural root cause

### Root cause #1

`type: implicit-contract`

The pick asks who moves the ticket (`next_actor`) and never what is different since the last run. The ledger kept counters and one-shot flags for each kind of failure, and no record of the state a run was started on. So every new way for a run to end without a result needed its own guard, and each was written after its own incident: nine places end a run uncharged (counted in rca-ask7444-no-verdict-three-rounds-2026-12-24.md, PR 1677), and none of them is asked about at the pick.

### Root cause #2

`type: process`

"Returns to the pool" was treated as an exit. It is only one when something will be different the next time.

## What the open PRs close

Read against the 74 repeats. None of them is a no-repeat rule.

| PR | What it does | Repeats of that night it closes |
|---|---|---|
| 1677 | a commit check without a verdict costs nothing | 0: the log has no `COLLISION` in the window. Its marks (`env_halt`) feed this rule |
| 1648 | a job GitHub never started is "not run" | 0 starts. It stops false red checks since 2:35 AM PT, which would have become such starts |
| 1709 | a waiting repair before a fresh ticket | 0: it changes the order, not the number |
| 1715 | empty repos are asked last | 0: it saves dispatcher turns, not starts |
| 1550 (not on the list, found in the search) | the next runner takes a refused ticket in the same pass | the cause of the 5 capability repeats, and of the halts from a second runner without credit. Under it a refusal is a charged attempt, so the same ticket could still come back twice: the rule here covers that |

## Contributing factors

- The second runner had no credit all night, so every capability refusal ended without a label.
- Bedrock and the second runner failed on several tickets within the hour, which halted 7 runs.
- Three readers can review a head (the worker, the redrive, the ladder) and the worker's log names only its own. The first replay of this RCA read only that log and held one start too many (ASK-7913, 12:34). It reads the review files now, and a test keeps that case.

## Fixes shipped

- `attempts-ledger.py` keeps the state a run was started on (`last_start`) and how it ended. One writer, as for the other marks.
- `pick_reason.py` compares that state with now. Three answers: **go** with the reason named on the pick line and the start line; **hold**, when the change that is due has an actor; **ladder**, when nothing is due.
- `linear-worker.sh` asks it in one place, right after `next_actor`, for builds only.
- The one hold has a coded exit: the review of the pushed head, else cap-ladder.py after two hours. Nothing changed: cap-ladder.py at once, which gives the ticket another runner or another scope. No limit is raised. The two hours are one beat of cap-ladder.py.
- A ticket another live run holds is not judged. The claim refuses it, as before.
- A rule that cannot tell lets the ticket through.
- `kipi-dispatch.sh`: a run that refused within ten seconds is logged as refused, with its reason, and pages nobody. It was called DISPATCH DIED (PR #1508, 12-23 8:54 PM PT).

## Verification

Replay of the real log through the function the worker calls (`starts_per_ticket.py --rule`):

| | Starts | Per ticket |
|---|---|---|
| real | 129 | 2.35 |
| with the rule | 121 | 2.20 |
| with the rule, at most (one later start for each ticket still held at the end) | 125 | 2.27 |

- Repeats that start on a state the last run already had, with no exit due: 8 before, 0 after.
- `test_pick_reason.py`: the replay is red with the old rule and green with the new one. 11 passed.
- `test-worker-no-repeat.sh`, the real worker in a scratch folder: 9 of 9. On main's worker 5 of the 9 fail.
- `test-dispatch-liveness.sh`: 23 passed, with the real refusal text, and a crash after an older refusal still reads DIED.
- **Not proven:** the live effect. It needs a night after the merge.

## What this does not fix

**The target of 1.3 is not met by this change.** With the rule and without the 41 review repeats the night would have been at 80 starts, 1.45 per ticket. The rest is the review loop, and its cause is what the builder hands in: 22 tickets needed more than one review. A limit on review rounds would hit the number and strand the tickets, so none is added.

## What the first version got wrong

PR 1726's first push was red in eight test files, and three of them were right about the code:

- It held a halted ticket until a runner had answered. In an outage the next tick then starts another ticket, so every ticket gets a dead start and a note on it. The number per ticket looks better and the night is worse. Taken out, with its clock.
- It judged a ticket whose builder was still running as "changed nothing" and handed it to the ladder. A live claim now ends the question.
- It sent a ticket to the ladder as soon as its hold for the second runner ended. That hold promises one more run, so it gets one.

That took the replay from 116 starts to 121. The eight files should have run before the push: they are the ones that drive this pick.

## Lessons

- Going back to the pool is an exit only when something will be different next time.
- A replay must read every source the rule reads, or it flatters the rule.

## Action items

- [x] The measuring script, with a replay of any window, owner: sana, type: test
- [x] One rule at the one place of the pick, with a reason on every repeat, owner: sana, type: gate
- [x] A refusal is not called a death, owner: sana, type: code
- [ ] Owner: sana, type: test. After the merge, one night: `starts_per_ticket.py --since <10 PM> --until <8 AM>`, and grep `again: ` in the worker log
- [ ] Owner: sana, type: process. The review loop: why a first build does not pass its first review (ASK-7973 has the reviewer's side, nobody has the builder's)

<!-- rca-recurrence-skip -->
Not a recurrence of ASK-6627-review-cap-grants-round3.md: that one is about a review round that was claimed and never returned, in the issue runner. The match is on the word for a missing outcome.
