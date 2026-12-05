# RCA: ASK-6292 (kipi-system PR #1020) reached the review cap with no approving verdict

**Date:** 2026-12-05
**Trigger:** the round 3 delta review of PR #1020 returned REQUEST CHANGES (one major, one minor). The cap is 3 rounds, so no round 4 was started.
**Surface-fix commit:** pending (pushed after round 3; not yet reviewed)
**Structural-fix commit:** pending (same PR)

## What happened

- Round 1 (counted) was my own `timeout 580` wrapper killing the reviewer at rc=124. The engine is bounded at 2400s by the script. An aborted review still counts as a round (see rca-ask-5352-review-cap-2026-11-23.md, root cause #2).
- Round 2 (head ba628141) found four defects: an empty post-exclusion diff could post green, a delta round dropped case-data hunks with no log, the posted note echoed path text, a blank `KIPI_REVIEW_CASE_PATHS` hit an unbound array on bash 3.2. All four fixed in 872ad346.
- Round 3 (delta ba628141..872ad346) found a defect inside the round 2 fix: the new refusal fired on a delta that only touches case data, so the required status stayed absent on that head for every later run. Plus a refusal message that blamed the exclusion when 0 paths were excluded.

## Surface symptom

`kipi/reviewer-approved=failure` on head 872ad346; no approval on the PR.

## Surface root cause

The round 2 fix for "empty diff must not move the gate" copied the full-read refusal into the delta path. A delta that only touches case data is the normal shape of an investigation landing, and the script has a fallback for deltas it cannot use (read the whole PR). The refusal did not use it.

## Structural root cause

### Root cause #1: each fix was a guard added at the symptom, with no enumeration of the routes into it

type: process

An empty diff can come from three routes: a full local diff, a delta, a head already inside its base. Round 2 named the first two as one route; round 3 found the third message wrong. The fix is a table of routes and their outcomes, written before the code. This is the same shape as "N patches mean one missing authority".

### Root cause #2: my test for the round 2 fix covered the refusal and not the delta that must NOT refuse

type: missing-test

The new test asserted the all-excluded full read refuses. It had no case where a delta is all-excluded and must fall back. A test written from the fix, not from the route table, passes while the route stays broken.

## Verification

- Fix for round 3 (not yet reviewed): delta emptied by the filter clears the delta base and reads the whole PR; the refusal message branches on the excluded count.
- test-review-large-pr-local-diff.sh, 13 checks, green. New case: a case-data-only delta exits 0 and reads the whole PR. Mutant removing the base clear: KILLED (`FAIL: fallback did not read the whole PR`).
- Neighbour test-review-delta-round.sh: green (24 checks) before the round 3 fix; re-run result in the PR thread.

## Contributing factors

- My own `timeout 580` spent round 1 before any engine verdict existed.
- The round counter counts aborts, so the cap left one real round fewer than it looked.

## Fixes shipped

- ba628141: local diff on HTTP 406, case-data exclusion, logged list.
- 872ad346: round 2 findings.
- Round 3 fix: pushed to PR #1020, unreviewed.

## Recurrence

Not recurring; first time. A repeat would show as another refusal-on-a-valid-route finding in a later round.

## Action items

- [ ] review the round 3 fix on PR #1020 (one delta round, then merge) — owner: cap-ladder.py rung 1 via linear-worker.sh — type: process
- [ ] after merge, run the fixed reviewer once against the oldest blocked consulting PR over 300 files and record the verdict on ASK-6292 — owner: linear-worker.sh (ASK-6292 stays In Progress) — type: process
- [ ] a run killed by an outer timeout is not counted as a review round (already tracked by the ASK-5352 RCA) — owner: sana — type: code

## Lessons

- Never wrap the reviewer in an outer `timeout`: the script bounds itself and an abort spends a round.
- When a guard is added for one route into a state, list every route into that state first, and write one test per route, including the one that must not trip the guard.
