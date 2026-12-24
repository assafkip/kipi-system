# RCA: a ticket held without a charge posts the same two notes again at every dispatch

**Date:** 2026-12-24
**Trigger:** The second reader refused PR #1677 (ASK-7444) in its third round, on head d34bf1087. Three rounds is the cap, so a fresh agent took it.
**Surface-fix commit:** the commit that adds this file
**Structural-fix commit:** the commit that adds this file

## What happened

PR #1677 makes a commit check that gave no verdict cost the ticket nothing: no rework build, no attempt, the edits wait for the next dispatch. The attempt counter was also the only thing that ended the repeated notes. With no charge, and the machine lock still jammed, every dispatch posts the same two comments on the ticket: "Picked up by the autonomous worker. Attempt 1 of 3." and "Worker run completed. See the branch/PR for the diff." There is no limit on how often.

Four findings in three rounds:

- Round 1: the commit of the second runner with no verdict parked the ticket. A red test that quotes the marker's words was read as no verdict.
- Round 2: kept edits of the second runner were counted before a commit held them.
- Round 3: the place without a PR sets one of the two marks and not the other.

## Surface symptom

The second reader's two dispatches on one ticket, lock jammed both times:

```
start ASK-811 ... (attempt 1/3)
ASK-811: no attempt charged: the commit check got no verdict twice; ...
start ASK-811 ... (attempt 1/3)
ASK-811: no attempt charged: the commit check got no verdict twice; ...
'still stands' lines in the log: 0
ledger: {"ASK-811": {"env_halt": true}}
```

## Surface root cause

In `linear-worker.sh` on d34bf1087:

- Line 5567, no PR and no verdict: claims `env_halt`, not `halted_pickup_noted`. The next dispatch reads the second one before it posts the pickup note (line 4164).
- Lines 4620 to 4622: every run where the builder exits 0 clears `halted_pickup_noted` and posts "Worker run completed", before anybody asks what the commit did.

The one-line repair of the first point stops one of the two comments. The second one would still repeat.

## Structural root cause

### Root cause #1

type: code-defect

"No attempt charged" is one outcome for the ticket, and the worker has no name for it. Each place writes its own set of marks by hand. Counted on d34bf1087, the ticket loop has nine such places and two different sets:

| Place | `env_halt` | `halted_pickup_noted` |
|---|---|---|
| hold while the second runner is down | yes | no, no note was posted in this pass |
| disk floor, before the tree is cut | yes | no, no note was posted in this pass |
| the runner itself is unavailable | yes | yes |
| no verdict at the second runner | yes | yes |
| the second runner is unavailable | yes | yes |
| the reviewer's runner is unavailable | yes | no |
| failed closed-PR read | yes | no |
| no verdict, no PR | yes | no |
| same refusal on a third ticket | yes | yes |

The first two are right to differ, and nothing in the code says so. The three "no" rows below them are the defect. Main has two of the three. A no-verdict commit on a branch that already has a PR reached no such place at all: no mark of either kind.

### Root cause #2

type: implicit-contract

The attempt counter had a second job nobody wrote down: it was the limit on repeated comments. The comment at line 4157 records that for the runner's outage of August. A place that stops charging takes that limit away, and nothing tells its author.

### Root cause #3

type: missing-test

Cases C1 to C10 look at builds, commits, the ledger and the log. None counts what is posted on the ticket, and none sends the same ticket out twice while the lock stays jammed and the first runner holds the edits.

## Verification

Case C11 alone, two dispatches with the lock jammed and a third with the lock free. Ran it on both workers and got:

```
d34bf1087:  held=2; 2 pickup, 2 completed; then 3 and 3
this tree:  1 pickup, 0 completed; then 1 and 1
```

C12 passed on both: a charged run lets the next pickup note go out. It is there against the trap below, not against d34bf1087.

C13 (held before any pickup note) passes after the repair of its own counter.

One deliberate break for each decision point, C11 to C13 run on each:

| Break | Red |
|---|---|
| "completed" is posted without a verdict | C11 |
| the hold leaves the pickup mark out | C11 |
| a charge keeps the old note | C12 |
| marked before any note was posted | C12, C13 |
| the one place does not hold | C11 |

Whole files on the new worker, on the Mac: `test-worker-build-route.sh` 30 passed, `test-worker-closed-head.sh` 10, `test-worker-starts-review.sh` 16. `test-worker-env-halt.sh`, `test-worker-env-halt-bounds.sh` and `test-dispatch-disk-floor.sh` did not get a quiet Mac (load over 40 for 20 minutes); GitHub runs them on the pushed head.

## Contributing factors

- Rounds 1 and 2 were repaired at the line the reader named. Each repair added one more place that writes the marks by hand.
- The obvious repair is also a trap: a run that ended at the wall clock is charged, and its commit can end with no verdict too. With both marks set by hand there, the next pickup note, "Attempt 2 of 3", would never be posted.

## Fixes shipped

- `hold_uncharged` in `linear-worker.sh` is the one writer of the two marks. All places in the ticket loop call it. It claims `env_halt`, and it claims `halted_pickup_noted` only while this pass's pickup note is true: posted, and no attempt charged since.
- A no-verdict commit is held at one place, before the review step. It covers the ticket with a PR, the ticket without one, and the second runner.
- "Worker run completed" is posted only when the commit got a verdict.

## Recurrence

<!-- rca-recurrence-skip -->

The RCA of 2026-12-23 on this ticket is about who has the machine lock. This one is about what the worker writes when the lock did not free.

## Action items

- [x] One writer for the two marks, called from every place in the ticket loop. Owner: Sana on #1677, type: code
- [x] Case C11: two dispatches under a jammed lock give one pickup note and no "completed" note. Owner: Sana on #1677, type: test
- [x] Case C12: a charged run whose commit got no verdict does not silence the next pickup note. Owner: Sana on #1677, type: test

## Lessons

- When a counter stops counting, look for what else it was limiting.
- Two findings of one shape in one PR are a missing function, not two missing lines.
- A reader's repair names the line he saw. Count the siblings before taking it.
