# RCA: a stop at GitHub was paused by hand and ended by hand, for the fourth time

**Date:** 2026-12-24
**Trigger:** the founder, about two private repos that stood still from 2:37 AM to 11:52 AM PT
**Surface-fix commit:** pending (a session removed the pause files at 11:52 AM PT)
**Structural-fix commit:** pending (this branch, on top of PR 1648)

## What happened

GitHub started no jobs in the private repos, because of a payment stop. Every check ended as "failure" within seconds, which the fleet's readers take for a red build. Ten minutes later a session stopped all starts in both repos with a file, before the fleet had handed a ticket back for it. The fleet should have kept building and reviewing, spent nothing on the checks, and come back when GitHub did.

## Surface symptom

The first job without a step was created at 10:37:13Z. From 11:06Z on the dispatcher's log says `FAIL kill-switch: .kipi-no-dispatch is present, this repo is off limits`, 572 times for the two repos until the files were removed. No redrive for a refused check stands in the log between the first refusal and the pause; that the old readers would have made one is shown by the tests of PR 1648, not by this night. After the return, every push to one repo's main was red on `log not found: 159376539369`.

## Surface root cause

GitHub reports a job it refuses to start as `conclusion: failure` with no step. The reason stands only in the annotation of the check run: "The job was not started because recent account payments have failed or your spending limit needs to be increased." No script of the fleet read that.

## Structural root cause

### Root cause #1

type: implicit-contract

"Failure" was taken to mean that the code was tested and is bad. Four readers held that belief, each on its own: the red-CI redrive, the cap ladder, the scan that reads each repo's nightly, and one repo's own reader of the nightly.

### Root cause #2

type: missing-test

Nothing asked GitHub whether it is back. The old way back needed a person or a push. With the repos paused by hand nobody pushes, so the pause kept its own end from being seen.

### Root cause #3

type: process

The stop came on 2026-10-17, 2026-11-19, 2026-11-24 and 2026-12-24. The first three each became tickets (ASK-2726, ASK-5469, ASK-5605) that told somebody to look and run the checks again. Each closed with its own stop. None changed the fleet.

## Did the fix exist, and why did it not work

Two pieces existed.

- `env-failure-lib.sh` and `env_halt` in the worker read the refusal of a run on this Mac, from its output. A check at GitHub is outside their reach, so this stop stayed unseen.
- PR 1648, written the same morning, makes the shared reader hand such a check on as "has not run". It is right and covers root cause #1 for two of the four readers. It sends the runs again only after GitHub started a newer job, so it still waited for a push. It sees only checks on a PR, so a missed nightly stayed missed.

## Verification

- `test_github_stop.py` plays the stop from start to end against the dispatcher's own tick block, on GitHub's real refusal, with a fake GitHub that keeps state. The checks read as waiting, the redrive hands nothing back, the fleet asks once an hour while the bill is unpaid, and after the payment both PR runs and the nightly run again. Nobody pushes and no pause file is written. Ran `pytest test_github_stop.py test_gh_not_started.py`, got `32 passed`.
- 7 breaks in the reader and 3 in the nightly scan, one per decision: each one made its test file fail. With "never asks" the stop does not end, which is PR 1648's behaviour alone.
- `pytest test_fleet_full_suite_scan.py`, got `35 passed`.
- A drill on GitHub's own records of that day, with a `gh` that notes a rerun and does not send it: a refused run read as refused, a really red one did not, and one tick asked for the waiting run and for the missed nightly.
- Not verified: a live stop from its first minute. It needs the next one, or a repo whose spending limit is set to zero.

## Contributing factors

- A pause file has no end of its own. Only its writer knew what would lift it.
- The pause stopped everything in the repo, also the building and the reading, which need no GitHub job.
- A rerun keeps the day the run was created, so a search for newer runs never finds it.

## Fixes shipped

- Surface fix: the failed checks were run again by hand on 2026-12-24.
- Structural fix: `gh_read.py --rerun`, once a tick, asks GitHub with one waiting run an hour and brings back what was missed, the nightly included. No pause is needed, because a check that has not run costs nothing. `fleet-full-suite-scan.py` no longer calls a nightly that never started a red main. The one repo with its own reader of the nightly gets the same rule there.

## Action items

- [ ] Merge PR 1648, then this branch, and see the line "did not start the jobs" or none in the dispatch log. owner: sana, type: code
- [ ] One repo's reader of the nightly passes over a run that never started. owner: sana, type: code
- [ ] The small-change lane of `pr-review-agent.sh` waits 30 minutes for a check that GitHub will not start; let it end at once when the reader says `notStarted`. owner: sana, type: code

## Lessons

- A pause needs its own way back in the same change. If only a person can lift it, it is not finished.
- Ask what a "failure" proves. A job without a step proves nothing about the code.
- When the same stop makes a third ticket, the ticket is the symptom.
