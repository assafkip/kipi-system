# RCA: ASK-6292 (kipi-system PR #1020) reached the review cap with no approving verdict

**Date:** 2026-12-05
**Trigger:** the round 3 delta review of PR #1020 returned REQUEST CHANGES (one major, one minor). The cap is 3 rounds, so no round 4 was started.
**Surface-fix commit:** 3ec673f2 (round 3 fix; round 4 found two defects in it)
**Structural-fix commit:** the round 4 commit on PR #1020 (one producer of pr.diff, route table below)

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

## Round 4 (head 3ec673f2): the same class, a fourth time

Round 4 found two more defects inside the round 3 fix. MAJOR: the fallback re-fetch kept the delta's `EXCLUDED_COUNT` and `pr.excluded`. On the `gh pr diff` route the re-fetch never resets them, so the prompt and the public comment claimed case data was left out of a diff that still held it. MINOR: the 0-byte guard was narrowed to `LOCAL_DIFF_MODE=1`, so an empty rc-0 gh diff after the fallback posted green. Both come from root cause #1: the fallback added a route and nobody listed what it inherits.

## Route table: every way pr.diff is produced (written before the round 4 fix)

One producer, `produce_pr_diff`, makes every row true. At entry it resets `LOCAL_DIFF_MODE=0`, `EXCLUDED_COUNT=0` and empties `pr.excluded`. Every route then removes case-data paths and counts what it removed. After the last production, one unconditional check refuses a 0-byte `pr.diff`.

| # | Route | How the diff is made | Case-data exclusion | Counter state after | 0-byte outcome |
|---|---|---|---|---|---|
| R1 | gh ok, no case paths in the PR | `gh pr diff` | filter runs, removes nothing | count 0, list empty, no NOTE, no comment note | refuse, exit 1, no engine, no status |
| R2 | gh ok, case paths in the PR | `gh pr diff`, then the case-block filter | `diff --git` blocks under a case path removed | count = blocks removed, list = their names | refuse (names the count) |
| R3 | gh 406, too many files | local `merge-base..head` with exclude pathspecs | pathspec | count from `git diff --name-only`; `LOCAL_DIFF_MODE=1` | refuse (names the count) |
| R3f | R3, but the refresh of `origin/<base>` fails (added after PR #1021 round 1) | none: a stale base would put other PRs' commits in the diff | n/a | n/a | exit 9, no status |
| R3l | gh 406 "maximum number of lines" (added after PR #1021 round 1) | as R3 | as R3 | as R3 | as R3 |
| R4 | gh fails any other way (500, other 406, auth) | none | n/a | n/a | exit 9, no status |
| R5 | delta (record base or `--base`), non-case change | local `base..head` with exclude pathspecs | pathspec | count = case paths in the delta | not reached (diff non-empty) |
| R6 | delta emptied by the exclusion | R5 gives 0 bytes, `REVIEW_BASE` cleared, producer runs again as R1, R2 or R3 | as the whole-read route | reset at entry; reflects ONLY the whole read | refuse if the whole read is also empty |
| R6a | R6 landing on gh ok (round 4 major) | `gh pr diff` + filter | filter | delta counts gone; the whole read's own count | refuse if empty |
| R6b | R6 with an empty rc-0 gh diff (round 4 minor) | `gh pr diff` returns nothing | filter, nothing to remove | count 0 | refuse, exit 1, no status |
| R7 | delta base cleared before the fetch (merge of base crossed, base not an ancestor, nothing new, same head) | as R1, R2 or R3 | as that route | as that route | as that route |
| R8 | same head, record reusable | as R1-R3 first; the reuse check runs after the refusal | as that route | as that route | refuse before reuse (a reused verdict on a head with nothing readable is not posted) |
| R9 | explicit `--base` with an identical tree, or `--base` equal to the head | none: refused before the fetch | n/a | n/a | exit 1 (existing guard, unchanged) |

PR #1021 (cap-ladder.py closed #1020 on rung 2 and opened #1021 from the same branch) round 1 was a whole read. It confirmed the round 4 class is closed (stale counters, 0-byte green: attacked, not found) and raised four findings in a different class:
- major, fixed: the 406 route swallowed a failed `origin/<base>` refresh (row R3f).
- minor, fixed: the 406 match needed the file-count wording (row R3l).
- minor, fixed: a rename out of case data was logged by its non-case name.
- minor, rejected: on a delta round of a >300-file PR, `pr.files` is empty, so model routing picks Opus. Reason: the fallback is the stronger reviewer, so a verdict is never weaker; a real fix needs a merge base on the delta route, which is a new route with the R3f stale-base hazard. Quality before price.

Behaviour change, stated: before this fix a gh-served diff carried case data to the engine (R2) and an empty gh diff could post green (R1, R6b). Both now match the 406 route. A PR whose whole change is case data now refuses on every route, not only on 406. That leaves such a PR with no review path; captured as spillover, not fixed here.

## Round 4 fix: verification

- Structural: `produce_pr_diff` is the one producer of `pr.diff`. It empties `pr.excluded` at entry, `fetch_pr_diff` filters a gh-served diff with `filter_case_blocks` and recounts from the same list on every route, and one unconditional check after the last production refuses a 0-byte `pr.diff`.
- test-review-large-pr-local-diff.sh: 23 checks, one per route-table row (R1 to R9, plus R1-empty, R2-crafted, R2-empty). The `gh` stub now has an `ok` mode that SERVES the diff.
- Control: the same test against the round 4 script (3ec673f2) goes red at R1-empty: a 0-byte gh diff posts `kipi/reviewer-approved=success`.
- Mutants (mutate.py, green baseline per experiment): list reset removed, gh route unfiltered, refusal narrowed to local mode, filter a-side, b-side, quote strip, name cut, count-0 log line, fallback re-produce. Results in the PR thread.

## Contributing factors

- My own `timeout 580` spent round 1 before any engine verdict existed.
- The round counter counts aborts, so the cap left one real round fewer than it looked.

## Fixes shipped

- ba628141: local diff on HTTP 406, case-data exclusion, logged list.
- 872ad346: round 2 findings.
- 3ec673f2: round 3 findings.
- Round 4 fix: one producer, gh route filtered, unconditional 0-byte refusal (this RCA's route table).

## Recurrence

Recurred once inside this PR: round 4 found the same class (a route nobody listed) in the round 3 fix. The route table plus one test row per route is the structural answer. A further repeat would show as a review finding on a route missing from the table.

## Action items

- [x] delta-review the round 4 fix (moved to PR #1021 by cap-ladder.py rung 2): round 1 REQUEST CHANGES (fixed), round 2 APPROVE WITH NITS at 050ac9c7 — owner: sana — type: process
- [ ] re-review the CI fixture fix pushed after that approval (test-severity-floor.sh stubs answered `pr diff` with 0 bytes, which the reviewer now refuses; 218/218 green after the fix, same as origin/main). The reviewer status is ABSENT on the new head, so auto-merge waits — owner: review-redrive.py, run by linear-worker.sh — type: process
- [ ] a PR whose whole change is case data has no review path (spillover sp-7cdc0ca3) — owner: sana — type: code
- [ ] after merge, run the fixed reviewer once against the oldest blocked consulting PR over 300 files and record the verdict on ASK-6292 — owner: linear-worker.sh (ASK-6292 stays In Progress) — type: process
- [ ] a run killed by an outer timeout is not counted as a review round (already tracked by the ASK-5352 RCA) — owner: sana — type: code

## Lessons

- Never wrap the reviewer in an outer `timeout`: the script bounds itself and an abort spends a round.
- When a guard is added for one route into a state, list every route into that state first, and write one test per route, including the one that must not trip the guard.
