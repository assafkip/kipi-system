# RCA: PR 1550 was refused three times, each time for what happens after the worker's own ledger

**Date:** 2026-12-24
**Trigger:** third REQUEST CHANGES on PR #1550 (ASK-3817), 3:08 AM PT, at 1b4369991. The standing order is three failed rounds, then an RCA and a fresh agent.
**Surface-fix commit:** pending (ASK-3817)
**Structural-fix commit:** pending (ASK-3817)

Problem-class: C04
Whole fix: every outcome of the second runner in linear-worker.sh writes only fixed words into the attempts ledger, and one test drives each outcome from the worker through the converge stop page to the ticket key.

## What happened

The PR makes the worker go Codex, other Codex login, Opus in one pass. Three review rounds found a major in it. Expected after round 2: no more majors in the outcome block. Actual: the repair of round 2 is the line round 3 refuses.

| Round | Time (PT) | Finding | Status |
|---|---|---|---|
| 1 | Dec 23, 6:07 PM | the last runner crashes with no answer, and the ticket is still parked or charged | repaired |
| 2 | Dec 23, 6:36 PM | Opus says no while Codex is only down, and the ticket is parked for good; all runners down repeats a paid build and a comment | repaired |
| 3 | Dec 24, 3:08 AM | the repair of round 2 puts the runner's own text into the ledger, and from there into a ticket key | open |

## Surface symptom

The review's reproducer, three refusal texts for one condition, through the real `alert-to-linear.py`:

```
445de3a3d56879fd | converge ASK-811: stopped, no PR after round 1 [no-diff] opened no PR: Opus, standing in ...
dfd512fc96240a1b | converge ASK-811: stopped, no PR after round 1 [no-diff] opened no PR: Opus, standing in ...
7f80193bf86d485a | converge ASK-811: stopped, no PR after round 1 [no-diff] opened no PR: Opus, standing in ...
```

Three keys mean three tickets for one condition.

## Surface root cause

`linear-worker.sh:4952` builds `STANDIN_WHY` with `$CODEX_WHY`, up to 1500 bytes the runner wrote itself. Line 5429 gives it to `bump_attempt`, so it becomes the ledger `why`. `converge.sh` reads that `why` back and puts it on its exit-7 page.

## Structural root cause

### Root cause #1: a new outcome was added without a list of who reads it
type: implicit-contract

The ledger `why` is a closed vocabulary. The rule stands in a comment in `no-pr-reason-lib.sh` (lines 12 to 15), next to the reader. The writer in `linear-worker.sh` has no check, so a new writer with free text passes every test. All three rounds have this shape: a new outcome in the worker, and one reader of it (park label, comment, page) that nobody walked.

### Root cause #2: the scenario suite stops at the worker
type: missing-test

`repro-second-runner-chain.sh` counts calls, parks, attempts and pages of one worker pass. The page in round 3 comes from `converge.sh`, one process further. The suite printed `pages=0` for `opus-refuses` and was correct about the worker only.

### Root cause #3: the launch census knows variable names, not launches
type: missing-test

The minor of round 3. `test-worker-guard-settings.sh` finds agent launches by a list of variable names. The second runner is now started through `$cmd`, which is not on the list. Its own staleness check wants 3 launches and still finds 4. The guard set is passed today; the check that keeps it passed is gone.

## Verification

Read both lines at 1b4369991: 4952 writes `$CODEX_WHY` into `STANDIN_WHY`, 5429 passes `STANDIN_WHY` to `bump_attempt`. Ran the same search on origin/main, got: `bump_attempt` there takes only fixed phrases, so the fault is new in this PR.

Ran the suites on the same code, got: env-halt-bounds 52 passed, env-halt 89 passed, terminal-states 39 passed. All green with the fault in place, which is root cause #2.

The reproducer for the ticket keys and the one for the census were run by the reviewer, not again by me.

## Contributing factors

- The refusal text is useful to a reader, so it was put in the message that everything shares.
- The first reader (Codex, 4 minutes) approved this head with no finding. Opus with tools (28 minutes) found both. One reader was not enough for this file.
- Each repair was tested against the finding it answered, and not against the next process.

## Fixes shipped

None yet. The next agent on ASK-3817 makes these:

- Surface fix: the ledger gets fixed words, for example `opened no PR: the second runner did not finish it either`. The log line and the comment on the ticket keep the full text.
- Structural fix: a scenario runs `opus-refuses` twice with two different refusal texts and wants one ledger `why` and one ticket key. Red on 1b4369991 first.
- Census: `$cmd` goes on the launcher list, and the `cmd=` lines are no longer skipped as plain assignments. Red first by removing `--settings` at line 757 in a copy.

## Recurrence

<!-- rca-recurrence-skip -->
Same ticket, other cause: rca-codex-down-holds-tickets-2026-12-23 explains why the rule did not work before this PR. This file explains why the repair took three rounds.

## Action items

- [ ] The stand-in's ledger reason is a fixed phrase; owner: the next Sana agent on ASK-3817, started by the coordinator session; type: code
- [ ] A scenario proves that two refusal texts give one ledger reason and one ticket key; owner: the same agent; type: test
- [ ] The launch census covers the second runner again; owner: the same agent; type: test
- [ ] Before the next push, walk each value the outcome block writes (ledger reason, env_halt, second-runner-down file, outage line, commit message, comment) to its reader and name it in the PR text; owner: the same agent; type: process

## Lessons

- A repair that adds a value adds a reader. Find the reader before the push.
- Text a model wrote goes into a log or a comment, never into a key.
- A suite that ends where one process ends says nothing about the next process.
