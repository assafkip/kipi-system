# RCA: one repo gets every free lane while other repos have ready tickets

**Date:** 2026-12-23
**Trigger:** the dispatcher run of 3:58 to 4:20 PM PT started 4 tickets, all in one repo (ASK-7470)
**Surface-fix commit:** cabf929e3, pull request 1553
**Structural-fix commit:** cabf929e3, pull request 1553

Problem-class: C23
Whole fix: every pass that enters a repo moves the turn, under the dispatcher's lock, whatever kind of pass it is; the live number is 0 `turn: uneven:` lines in `~/.config/kipi/dispatch.log`.

## What happened

The dispatcher fills free lanes by asking repos for a ready ticket, one repo per pass. On 2026-12-23 it had free lanes and three repos with ready tickets. It asked the same repo on every pass, and that repo got all 4 starts. Expected: each repo with a ready ticket gets a start before any repo gets a second one.

## Surface symptom

`~/.config/kipi/dispatch.log`, 4:14 to 4:20 PM PT, the same line on each pass, with the same repo:

```
no free repo this cycle: every dispatchable repo already has a live run; asking whether <repo A> can take a parallel lane
dispatched ASK-7381, ASK-7399, ASK-7426, ASK-7695   (all in repo A)
```

It happened again at 6:14 to 6:23 PM PT the same day, before the fix was merged: 4 starts, all in one other repo.

## Surface root cause

`kipi-dispatch.sh`, the line that moves the turn:

```
[ "$SLOT_TAKEN" = "1" ] || [ "$SHARED_LANE" = "1" ] || [ "${CAPACITY_LANE:-0}" = "1" ] || cursor_set "$TARGET_NAME"
```

The turn did not move for a parallel lane in a busy repo, or for a capacity pass. Once every repo has a live run, every pass is one of those two, so the next pass starts from the same place and asks the same repo.

## Structural root cause

### Root cause #1

type: implicit-contract

The turn order was built when a repo could hold one run, so "enter a free repo" and "take a turn" were the same thing. Nothing stated that every way to start a run must move the turn. Two later features each added a new way and an exemption with it: parallel lanes (pull request 1216, 2026-12-15) and capacity passes (pull request 1298, 2026-12-19). Each exemption was reasonable alone. Together they covered almost every pass.

### Root cause #2

type: process

Four earlier pull requests fixed a case of "a repo with ready work is passed over", each at the place where it showed:

| Pull request | What it fixed | What it left |
|---|---|---|
| 650 | an urgent ticket waits days for its repo's turn | the order itself |
| 660 | one start per run of the dispatcher | the order once every repo is busy |
| 1298 | a repo that becomes free mid-run is not asked | added the capacity exemption |
| 1530 | one refused ticket ends a repo's turn | the order between repos |

None asked which repo has the next turn, and whether every kind of start moves it. No class held them together, so no count reached the limit of three.

### Root cause #3

type: missing-test

The order was tested only for free repos. No test had every repo busy and looked at which repos the starts went to. The capacity test checked how many runs started, not where.

## Verification

Was the whole fix already built? Ran `git grep` on origin/main for `cursor_set` and `dispatch-cursor`: one function writes the turn, one line calls it, and that line carries the exemptions. The same search finds `rotation()` as its reader, so the search does match. The order was there. The exemptions switched it off.

Ran `test-dispatch-pinned.sh` T12, which wraps the real rotation, cursor and repo selection cut out of `kipi-dispatch.sh`:

| Case | Before | After |
|---|---|---|
| two busy repos with work, then a second run | `a a a a a a / a a a` | `a b a b a b / a b a` |
| one free repo with nothing, two busy ones | `c c c c` | `c a c a`, no lane lost |

With the old line put back, the first case gives `a a b a b a / a a b` and the test is red.

A live run, 7:03 to 7:11 PM PT the same day, with the merged dispatcher and the wrapper from before the merge: 6 starts in three repos, in the order `a b c a b c` (ASK-7570, 7149, 6833, 7743, 7774, 7200). The next run, 7:27 to 7:50 PM PT, had both new files: 9 starts, three per repo, no repo twice in a row, and no uneven line. Its last ones were parallel lanes with every repo busy.

## Contributing factors

- The log said which repo was asked, but no line said that one repo got everything. It was found by counting by hand.
- The first version of the fix moved the turn in the wrapper, after the dispatcher's lock was released. Review round 1 of pull request 1553 caught it.
- A fault met on the way, not a cause: review rounds are counted per ticket. Pull request 1553 used all 3 for ASK-7470 and merged, so the reviewer refused pull request 1573, which adds this file, before its first review ("already has 3 claude review round(s)"). It belongs to the work "a capped PR always has a next step", which starts after pull request 1508.

## Fixes shipped

- Surface fix: the two exemptions are gone from the line above. Only the once-a-day urgent slot still takes no turn (cabf929e3).
- Structural fix: the same line. Every pass that enters a repo now moves the turn, so a new kind of pass moves it too unless someone adds an exemption, and T12 is red if that one is a parallel lane or a capacity pass. The wrapper also lets the other repos be asked before a repo gets a second start in a round.
- The wrapper prints `turn: uneven:` when a repo starts 3 runs in a row and no other repo was asked. Class C23 reads that line.

## Action items

- [x] Move the turn on every pass that enters a repo, under the lock. Owner: Sana. Type: code (pull request 1553)
- [x] Test the order with every repo busy, one break per decision. Owner: Sana. Type: test (T12 in `test-dispatch-pinned.sh`)
- [x] Print a line only when the problem happens, and read it in class C23. Owner: Sana. Type: code (the pull request that adds this file)
- [ ] Watch the live number for 7 days; the class closes itself when no line prints. Owner: `queue-throughput-watch.py`, which refreshes the classes. Type: gate

## Lessons

- An exemption from a shared order is a change to the order. Check it with all exemptions active at once.
- A test for fairness must look at where the starts went, not at how many there were.
- Known limit: inside the dispatcher's first loop a repo whose run ends at once can get two starts in a row. The uneven line prints from three, so this does not count as a return.
