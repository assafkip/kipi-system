# RCA: the pull request that ships road.yml used its three review rounds (ASK-3829)

**Date:** 2026-12-30
**Trigger:** PR 1968 reached its review cap with a change still asked for

- Severity: medium. Nothing wrong reached main or a project.
- Status: repairs are in PR 1968; the PR is at its review cap.

## What happened

PR 1968 lets the fleet sync bring the road judge's workflow to every project. Each read found one more place in kipi-system that relied on the old state, where no project had that file. The third read approved, the second reader then asked for changes, and the cap was reached.

## Surface symptom

- Round 1: `pr-owner.py` could not read the two workflow names in the shipped file, so a silent judge was never asked again.
- Round 2: the repair's note broke `test-pr-owner-contract.py`. GitHub's tests job was red for the same line.
- Second reader: `test_review_risk.py` fails in a project once the file is there.

## Surface root cause

`.github/workflows/road.yml` had two readers in kipi-system that were not in the order: the retry in `pr-owner.py`, and `test_review_risk.py`, which took the file as proof of being kipi-system.

## Structural root cause

### Root cause #1

type: implicit-contract

"A project has no road.yml" was an unwritten rule that other code relied on. The order listed who writes the file. It did not list who reads its name. A search for `road.yml` over scripts and tests before the build shows both places.

### Root cause #2

type: missing-test

No test runs the shared tests in a tree shaped like a project after the sync. The second reader had to build one by hand.

### Root cause #3

type: process

The read of round 2 started before GitHub's checks had ended. A red that GitHub reports for free cost a review round. The same order of steps cost PR 1966 its last round.

## Verification

- Ran `test_review_risk.py` in a made-up project with the shipped file. Before: `FAIL: road: .github/workflows/verify.yml exists`. After: `PASS`.
- Ran `test-pr-owner.py` with the old `pr-owner.py`: 2 of the new cases fail. With the new one: PASS.
- Ran `test-pr-owner-contract.py`: 64 promises, PASS.

## Contributing factors

- The first reader and the second reader look at different things, so a finding can come after an approval.
- An added order file closes the reader's door for a small change after the last round.

## Fixes shipped

- Surface fix: `pr-owner.py` reads a list of workflows, the project's default branch and the road job itself; `test_review_risk.py` decides on `instance-registry.json`. Both in PR 1968.
- Structural fix: none shipped. The two actions below carry it.

## Recurrence

The same three-round pattern hit PR 1966 on the same day, for root cause #3.

## Lessons

- A file that starts to exist in a new place has readers. Search its name over scripts and tests before the build.
- GitHub's checks end first, the reader starts after them.

## Action items

- [ ] Owner: Sana. Let `cap-ladder.py` take PR 1968 and PR 1966 once the lead lifts the pause file for them.
- [x] Owner: Sana. In this lane the reader starts after GitHub's checks are green. PR 1972 ran in that order.
