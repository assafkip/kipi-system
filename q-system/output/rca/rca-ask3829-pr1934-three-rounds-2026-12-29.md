# RCA: PR 1934 used three review rounds, the last two on one mark

**Date:** 2026-12-29
**Trigger:** PR 1934 refused at 2fcabd066, 2b4c90e70 and 293818bfa
**Status:** repaired on the branch by a second agent; both readers approved the repair at a78843a08, not merged when this was written
**Severity:** major (the change is held, nothing wrong reached main)
**Ticket:** ASK-3829, order ASK-3829-red-after-approval

## What happened

PR 1934 gives an approved change with a red required check a worker round. It was refused in three rounds. Round 1 found two readers of an approval that never asked for the red check. Rounds 2 and 3 found the same fault twice: a round that did not look at the red check, or could not commit its repair, was recorded as "found nothing to change". In round 3 one reader approved and the other refused.

## Surface symptom

From the reproducer of round 3, at head 293818bfadbe:

```
ASK-811: commit refused for good: ... uncommitted edits kept on refs/kipi/refused/ASK-811/..., tree is clean
"red_still_cb5cc934d789": true
#7 (ASK-811): approved at its head, verify is red there and the last round found nothing to change: offered again once main has moved
```

## Surface root cause

`q-system/.q-system/scripts/linear-worker.sh:6483` writes the mark `red_still_<head>` when the head of the tree did not move. After round 2 the write moved behind `PRIMARY_RC = 0` and an empty `$RUN_WIP$DISPUTED$REFUSED`. `REFUSED` holds a capability or scope refusal. A commit refused by the hooks is held in `COMMIT_REFUSED_WHY`, with exit 0 and an unmoved head, so the mark was still written.

## Structural root cause
type: implicit-contract

The mark states a positive fact ("a builder looked and found nothing to change") and is derived from the absence of other facts. The worker keeps the ways a round can end in at least six variables, and there is no single value that says how the round ended. Every end that is not listed counts as "looked, nothing to change", so each missing end is one more review round.

The tests of round 2 covered the end the readers had named (a crash) and not the list of ends. The written answer to round 2 claimed "no refused commit" from the name of a variable, and the answer gate checks that every place is answered, not that the answer is true.

## Verification

Run on copies of the reviewed head, the branch was not changed:

- Without the repair (`hc/after6`): `test_refused_commit.py` gave 1 failed, 1 passed. The failure is the refused commit that sets the mark.
- With the repair (`hc/after7`, one more condition on `COMMIT_REFUSED_WHY`): 2 passed. The second test is the control: a round that found nothing still sets the mark.

That repair was one more condition on the list and was not taken over. Files: `~/.local/state/kipi/prdos-only-path/results/red-check/ends/round3-repair.diff` and `test_refused_commit.py` beside it.

## Fixes shipped

- On the branch, not merged: the readers of an approval ask `required_red`; every red round is charged; a crashed builder sets no mark.
- The mark now comes from a statement: the builder writes `.sana-already-done`, and `already_done_exit` accepts it only when the head did not move, no edit is left and no commit was refused. No statement, no mark: the next run builds again, and the attempts cap ends it. In a red round the file starts no dispute and closes no ticket.
- Every red round whose builder ended with exit 0 is charged, also after a refusal file whose label did not land.
- Test: `test_a_red_round_without_an_accepted_statement_is_built_again`, five ends; it fails when the mark is written without the statement.

## Contributing factors

- The mark was added in round 1 to spare builds for a red check that the change did not cause. The attempts cap of 3 bounds that loop without the mark.
- CI of the round 2 head was red on `test-repo-preflight.sh` and was read only after round 2, so one more push was needed before round 3.
- The first reader of round 1 ended without a read, because both readers use one review tree. They run one after the other since round 2.

## Action items

- [x] Coordinator session of ASK-3829: neither; the mark stays and needs a statement. The choice was between (A) `round3-repair.diff` plus its test, about 15 lines, and (B) taking the mark out, so a red check costs at most three builds at one head and then goes to `cap-ladder.py`; B removes lines and this class of fault.
- [x] One row for each way a round can end: the new test holds five, crash is in `test_a_red_check_after_the_close_is_repaired_and_armed`; clock, usage halt and a crash beside a statement were run on the final code by hand.

## Lessons

- A mark that says "somebody looked" needs a positive sign from the one who looked. It cannot be the rest that is left when known faults are taken away.
- An answer to a finding that names a condition has to be run for that condition, not read from a variable's name.
- Read CI of a head before the review of that head starts.
