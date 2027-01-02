# RCA: GitHub refused the fleet's reads and the fleet read that as "no PR" and "nothing ready"

**Date:** 2026-12-23
**Trigger:** the coordinator saw "no PR #1552" for a PR that was open
**Surface-fix commit:** 282302555 (PR 1577)
**Structural-fix commit:** pending (ASK-7444, the shared reader)

Problem-class: C12
Whole fix: every fleet script reads GitHub through one reader, `gh_read.py`, which gives "GitHub did not answer" its own exit code (75) and its own words, and each caller that decides on a read has a third branch for it. Live number: lines in `~/.config/kipi/dispatch.log` matching `FAIL branch-protection: could not read the default branch` after the deploy, which must be 0 (200 on record, 12 of them on the evening of 12-23).

## What happened

From 6:45 to 6:58 PM Pacific on 12-23 GitHub refused the fleet's reads, because the account's 5,000 GraphQL points for the hour were used up. The dispatcher said "nothing ready" with 90 tickets ready, the reviewer said "no PR #1552" for an open PR, and preflight took whole repos out for bad credentials. Expected: each says it could not read, and goes on after the reset.

## Surface symptom

- `no PR #1552`, three times, and `no PR #1531` at 7:50 PM. Both PRs were open.
- `nothing ready (90 ready issue)` in `~/.config/kipi/dispatch.log`.
- `preflight REFUSED chief ... FAIL branch-protection: could not read the default branch`.

## Surface root cause

`pr-review-agent.sh` read each capped PR by its own call to learn whether it was closed: 117 reads per review of a kipi-system PR. Measured from 7:00 to 7:10 PM, all scripts together made 11,126 `gh` calls an hour. About 9,100 of them were GraphQL, and 5,932 of those came from this one loop.

## Structural root cause

### Root cause #1: a failed read has no value of its own

type: implicit-contract

35 scripts call `gh`, and 9 of them carry a private wrapper. Each throws the error text away (`2>/dev/null`) and turns "exit 1" into an empty string or an empty list. An empty list is also the true answer "there are none", so the caller cannot tell them apart. Each earlier fix of this class gave one caller a better guess.

### Root cause #2: nothing counted the use

type: capacity

No script measured calls or points, so a loop that grew by one call for each capped PR was seen only when the limit was reached. `gh api rate_limit` did not show it: GitHub keeps two counters for this login, and the free call shows one of them.

### Root cause #3: a fix to the reviewer does not reach a review started by hand

type: process

A review started in a lane runs the lane's own copy. Half an hour after PR 1577 was deployed, a review of PR 1581 still made 99 calls, and 33 lane copies were old.

### Environmental trigger

type: environmental-trigger

The points come back every hour. That is why the symptom goes away by itself and why no earlier fix was questioned.

## Verification

- Ran the 10-minute count before and after PR 1577. One review of a kipi-system PR: 117 to 124 calls before, 22 to 27 after. All calls: 11,126 an hour before, 3,304 after. Fewer reviews started in the second window, so the calls per review are the fair number.
- Ran the real dispatcher with a `gh` stub that refuses every read (`test-dispatch-refusal-consumer.sh`), got: the pass says "could not read GitHub", names the reset time, files nothing and charges nothing.
- Ran four reads with the same ETag against GitHub, got four 304 answers, and the REST counter stayed at 845. An unchanged answer costs nothing.

- Correction to the receipt of PR 1577 (closed 2026-12-24T04:34:24Z): its second review was a text-only read by Kimi, which could not run anything, so it is no proof. The proof is the review by Opus with tools, green tests on GitHub, and the count above.

## Contributing factors

- Is the whole fix already built? No. Searched `q-system/.q-system/scripts` on origin/main for a shared GitHub reader, for the reset header and for ETag use: 0 matches. Control: the same search finds 35 files that call `gh`.
- `rca-chief-bots-down-weekend-2026-12-20.md` did not end the class. It fixed how chief's bots notice a check that did not run (a daily live check, an alert that is not silenced). It did not look at a read that fails inside a check, and it did not touch GitHub reads.
- The 26 fix PRs placed in this class each repaired one check. None gave the failed read a value that the next caller could use.
- Tests stubbed `gh` with good answers or with an empty answer. None stubbed a refusal.

## Fixes shipped

- Surface fix: one query for all capped PRs (PR 1577, 282302555).
- Structural fix: pending. `gh_read.py`, its callers in preflight, the dispatcher, the PR watcher, the ticket sweep, the lane watchdog and the reviewer, one usage line per pass, and the handover of an old lane copy to the deployed reviewer.

## Action items

- [ ] Merge the shared reader with its callers and the refused-read test on the real dispatcher (owner: sana, ASK-7444) (type: code)
- [ ] Give `converge.sh` the third branch: on exit 75 stop with "could not read", spend no attempt, close nothing (owner: sana, the lane that holds PR 1550 and PR 1508) (type: code)
- [ ] Count the symptom line for C12 in `problem-classes.json`, so a return is seen by the class counter (owner: sana, ASK-7444) (type: gate)
- [ ] Hand an old lane copy of the reviewer over to the deployed one (owner: sana, ASK-7444) (type: code)

## Lessons

- An empty answer and no answer need different values at the place where the read happens. A caller cannot repair it later.
- The free `gh api rate_limit` call is not proof of room.
- Count the calls by caller before changing a caller. The loop that used 65 percent of the points was in none of the first guesses.
