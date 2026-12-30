# RCA: three refused review rounds on the conflict round (PR 1931)

**Date:** 2026-12-29
**Trigger:** three review rounds on PR 1931 (ASK-3829, order ASK-3829-conflict-round), each ended by a real major finding
**Surface-fix commit:** the local commit after 93874a763 on `sana/ASK-3829-conflict-round`, not pushed and not reviewed
**Structural-fix commit:** none yet

## What happened

The worker now takes main in itself, leaves the conflict in the files, and commits what the builder edited.
The repaired cases merged from the first round on. Every refusal was about the round that does NOT end well.

| Round | Head | Finding | Reader |
|---|---|---|---|
| 1 | 76c1894c1 | a deleted or binary file has no conflict marks, so an untouched conflict was pushed | Claude |
| 2 | c510a00dc | an unsettled round still said `ok` and `converged` | GPT and Claude |
| 3 | 93874a763 | the run record now said `failed`, so the ladder would wait for ever; GPT approved this head | Claude |

## Surface symptom

```
head 93874a763:  "outcome": "failed" (x2)   run_ended -> False
head c510a00dc:  "outcome": "ran"    (x2)   run_ended -> True
```

## Surface root cause

- `linear-worker.sh:6679` (round 2 repair) wrote `failed` into the run record of an unsettled round.
- `cap_states.run_ended` skips `failed`: it means that an outage did the work no good. The ladder clears the
  conflict cap only after an ended run, and the worker skips the ticket while the cap is set.

## Structural root cause

### Root cause #1: the readers of the state were not listed before it was changed
type: implicit-contract

The run record has two readers: `cap-ladder.py` (did the PR move) and `cap_states.run_ended` (did a run end).
The author opened the first, and the search output named the second, and it was not opened.

### Root cause #2: the unsolved case was tested only up to the first rung
type: missing-test

The hard case `unsolved` ended at "rung 1 taken". The stop came one step later, between rung 1 and rung 2.
A check that ends at a handover does not show that the next step takes the case.

## Contributing factors

- The case that ends well was right early, so attention went there.
- The order's check takes about 15 minutes, and each repair makes it start again.

## Verification

```
new tests on the reviewed worker (93874a763):  2 failed, 12 deselected
whole test_worker_closes_order.py, repaired:   14 passed in 461.99s
test-worker-rework-prompt.sh, repaired:        31 passed, 0 failed
seven hard cases, worker before the last repair: 6 merged; unsolved stays open, nothing pushed
```

## Lessons

- Before a value in a shared record changes, open every reader of that record.
- A case that ends at a handover is tested one step further, until the next owner has acted.

## Fixes shipped

None is on main. The repair is a local commit in the worktree of the branch:

- The run record says `ran` again. A run ended, and the head did not move. That is what the ladder needs.
- The closing line compares the PR's head on GitHub, so a refused push does not read as converged either (the
  minor finding of round 3).
- Two assertions: `cap_states.run_ended` answers yes after an unsettled round, and a refused push says
  `NOT converged`. Both tests fail on 93874a763 and pass on the repair.

## Not checked

- The repair has had no review. A fourth round is over the cap.
- The ladder was not walked from rung 1 to rung 4 with the real worker. Round 3's reader did that with the row
  `ran`, and it took rungs 1 to 4.

## Action items

- [ ] The lead of this plan decides on one read of the repair, or on a new order for it.
- [ ] Extend the hard case `unsolved` until rung 2, in `results/hard-cases/`.

PR 1931 was given up and closed on 2026-12-29. Its repair was not merged.
PR 1935 (`sana/ASK-3829-conflict-on-main`) replaces it.
