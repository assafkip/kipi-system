# RCA: PR 1548 reached its review cap on one kind of finding, a failed close that nobody hears about

**Date:** 2026-12-23
**Trigger:** review round 3 on PR 1548 returned REQUEST CHANGES at 7:16 PM PT, head 4548b565b
**Surface-fix commit:** the commit that adds this file
**Structural-fix commit:** the same commit

## What happened

- PR 1548 makes an alert a log row and not a ticket. All ten GitHub checks passed on its last head.
- Three review rounds were used. Round 1 found that a failed close in `fleet-health-daily.py` ended as a clean run. The fix covered one of the three functions that close tickets.
- Round 3 found the same fault in the other two. Expected: a run that could not close a ticket says so and exits 1. Actual: it exits 0 and records `errors: 0`.
- The ticket cleanup, the deploy proof and the follow-up work all wait on this PR.

## Surface symptom

A scratch test makes each closer in turn report one failed close, on the PR's head:

```
  sweep-regressed closed on recovery: 0 (errors 1)
FAILED test_each_closer[close_recovered_launchd] - assert 0 == 1
FAILED test_each_closer[close_recovered_sweep] - assert 0 == 1
2 failed, 1 passed
```

## Surface root cause

`main()` in `q-system/.q-system/scripts/fleet-health-daily.py` calls `close_recovered_launchd`, `close_recovered_sweep` and `close_quiet`. Each returns its own `errors`. Only `quiet["errors"]` is added to `outcome["errors"]` and to the exit code. The other two counts are printed and dropped. Those two functions are older than this PR; the message that now promises "filed or closed" is not.

## Structural root cause

### Root cause #1

type: code-defect

The three closers are three separate variables with three separate print lines. Nothing collects their results, so each new closer has to remember to report its own failure. Two of three did not. The round 1 fix added one more hand-written line where a loop over all closers was needed.

### Root cause #2

type: missing-test

The round 1 test, `test_a_daily_run_that_could_not_close_a_ticket_is_not_a_clean_run`, replaced the two older closers with a stub that always returns `errors: 0`. The test named both functions and declared them healthy. It passed because it removed the case that was wrong.

### Root cause #3

type: process

Each finding was fixed at the line the review named. No step asked which other call returns the same kind of result. The repo's rule for a returning finding is to fix its kind and not its line, and no check asks for that before a push.

## Verification

- The finding: ran `/private/tmp/claude-501/s/356927675798/scratchpad/test_r3_finding.py` against head 4548b565b, got 2 failed and 1 passed. The one that passes is `close_quiet`, so the test can tell a reported failure from a dropped one.
- The fix: ran `test_alert_opens_no_ticket.py` with the old `fleet-health-daily.py`, got 4 failed and 64 passed; with the new one, got 68 passed. The 4 are the two older closers, each with a reported failure and with a team that has no completed state.
- Looked for the same shape elsewhere: `grep` for every caller of the three closers and of `_done_state_id`. It found two more places, named under the fixes.

## Contributing factors

- The PR is large, so each round found one more part: round 1 two majors, the second review seat three majors, round 3 one major.
- The second seat reads only after an approval. Its three findings came after two rounds were already used.
- PR branches run only the fast checks on commit. Four red test files on the round 2 head were found by GitHub and the second seat, not before the push.

## Fixes shipped

- Surface fix: `close_recovered_launchd` and `close_recovered_sweep` count into `outcome["errors"]` and the exit code.
- Structural fix: `main()` runs the three closers in one loop that prints, sums and sets the exit code, so a fourth closer cannot be left out. The test has one case per closer.
- Same shape, found by the search: both older closers skipped a ticket without a word when the team had no completed state. That is now a failed close, as in `close_quiet`.
- Same shape, found on 2026-12-24 before the next review: a finding that could not be filed also ended with exit 0, and its Slack line opens no ticket since this PR. The exit code now follows the total of filing and closing errors. Ran the real job against a local fake board that refuses writes, got exit 1; the code before it gave exit 0.
- Same shape, left as it is: `launchd-health-check.py` calls `close_recovered_launchd` and prints the error count. It always exits 0 by its own contract. The ticket stays open, and the daily run tries it again and exits 1. A comment there says so.

## Action items

- [x] Put the three closers in one loop in `main()` that prints, sums into `outcome["errors"]` and sets the exit code. Owner: the fresh Sana agent that takes PR 1548 over (code)
- [x] Turn `test_a_daily_run_that_could_not_close_a_ticket_is_not_a_clean_run` into one case per closer, as in the scratch test, and see two of three red first. Owner: the same agent (test)
- [x] Commit this RCA and the widened `.prd-os/issues/ASK-7789.md` with that push. Owner: the same agent (process)

## Lessons

- A stub that returns "healthy" for a sibling is a claim about that sibling. Test the siblings before stubbing them.
- When a review names one caller that drops a result, list every caller that gets the same kind of result before the push.
