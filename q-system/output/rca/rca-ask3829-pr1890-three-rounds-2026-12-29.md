# RCA: the owed-order reader took any line that fits for proof

**Date:** 2026-12-29
**Trigger:** PR 1890 (ASK-3829, step C3) was refused in round 1 and in round 3
**Surface-fix commit:** fbfe93b02 (round 1, not enough)
**Structural-fix commit:** b5b0388c5

## What happened

`owed_orders()` reads `road-repairs.jsonl` and asks if a merged PR still owes a PRD OS order. Round 1 refused
it, round 2 approved it with two models, then main moved, the merge changed the test file, and round 3 read
the whole PR again and refused it.

## Surface symptom

Round 1: an order that only mentions a PR settled that PR's case. Round 3: a row about a fake green, or a repair
mark on an earlier head, opened a case for a PR that came with its own closed order.

## Surface root cause

- The search for the order took any text with the PR's number.
- The reader kept the PR number of a row and dropped its `what` and `head`.

## Structural root cause

type: implicit-contract

Both are one fault: the reader matched on the PR number alone, on both sides. A number says which PR is meant. It
does not say what is claimed about it. The second half became live between round 2 and round 3, when PR 1888 let
`list_repairs()` write a second kind of row into the same file. The branch was cut before that and no test
of the file's writer runs the reader.

## Verification

- `pytest test_road_repairs_list.py`: 15 passed. The fixture holds a fake-green row now, and a case merges at a
  later head.
- The live dry run on the real file: PR 1838 reads "closed without a merge".

## Contributing factors

- Two agents changed the same writer and its reader on one day, on two branches.
- The approval of round 2 could not be carried, because the merge of main changed the PR's own test file.

## Fixes shipped

- Surface fix: one fixed line, `Owed for: PR #n`, settles a case.
- Structural fix: a case needs a row without `what`, and the merged head has to be the head with the mark.

## Action items

- [x] The reader's fixture holds each kind of row the writer makes. Owner: sana. test
- [x] The alert asks for a step that `prd_road.py` accepts. Owner: sana. code
- [ ] Round 4 is not started by hand. `cap-ladder.py` takes PR 1890 as a capped PR. Owner: sana, PR 1890. gate

## Lessons

- A reader of a shared file names the kind of row it takes, and skips the kinds it does not know.
- A stacked branch reads main's changes to its input file before it asks for the first review.
