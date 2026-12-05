# RCA: PR #993 (ASK-6415) and PR #994 (ASK-6416) both used all 3 review rounds

**Date:** 2026-12-04
**Trigger:** round 3 of each PR. Both ended APPROVE WITH NITS with the reviewer status green, so both merge, but each spent the full cap. Reviews: `~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-993-20261204-{153807,155927,160727}.md` and `...__pr-994-20261204-{154413,160328,161504}.md`.
**Surface-fix commits:** c27ba22a, 172ca063 (#993); 4978ece3, b35c8d63 (#994).
**Structural-fix commit:** none in code. The fix is a pre-push habit, see Action items.

## What happened

- #993 round 1: the new test only grepped that a `flush_run_tokens "$PR_NUM"` line existed. Moving it above the block where the worker opens its own PR kept the test green. A post-loop flush sat after `done` of a piped loop and could never run.
- #993 round 2: the order check anchored on the quoted form `PR_NUM="$(` and on the last `done` in the file.
- #993 round 3: the broadened anchor would also match a future `PR_NUM=""` reset (declined: it fails loud).
- #994 round 1: the prompt said a WIP gets no PR. With a PR already open, the WIP lands on it and is reviewed. Rework rounds got two conflicting PR lines.
- #994 round 2: a WIP commit a hook refuses leaves `RUN_WIP` empty, and the worker opens the PR. Only one of the factual sentences was pinned by the test.
- #994 round 3: the pinned sentences are checked against the prompt text, not the kill path (declined: outside the DoR).

## Surface symptom

Six review rounds for two small worker changes. After round 1 there were 7 findings. 4 were a check that passed on a broken copy, or a sentence true on one branch only. 3 were the other way round: a check that would go red on correct code (#993 round 2 minor 2, the last `done` in the file; #993 round 3, a future `PR_NUM=""` reset; #993 round 3 also, the loop start found only by an exact `while` header). #994 round 3 (prose checked against text, not behaviour) is the first kind, not this one.

## Surface root cause

In #993, each check was written to match the fix as I wrote it (a line exists, a quoted form). It was not written to fail on the ways the fix can break. In #994, each prompt sentence was checked against the code branch I had read (WIP with no PR) and not against the other branches of the same `if` (PR already open, commit refused).

## Structural root cause

type: process

My negative self-test was one mutant per change: the one I thought of (revert `--pr "${4:-}"`, hard-code 1800). One mutant shows the check can fail. It does not show the check fails on the other likely regressions (move, unquote, invert, the other branch). The reviewer found those one per round, because nothing made me list them before push.

## Verification

- #993: `KIPI_WORKER_UNDER_TEST=<copy with the flush moved above the worker-opens-PR block, and the second PR_NUM assignment unquoted> bash q-system/.q-system/scripts/test/test-worker-run-tokens-pr.sh` exits 1 ("the $PR_NUM flush is missing or runs before the PR is final"). On the real file: 8 passed.
- #994: `mutate.py` inverting "opens none for that WIP" to "opens one" against `test-worker-rework-prompt.sh`: KILLED. On the real file: 26 passed.

## Contributing factors

- The worker's step 5 has five kill outcomes spread across two `if` blocks about 650 lines from the prompt. I read one.
- A piped `while` loop runs in a subshell; a statement after `done` cannot see its variables. The file says so at lines 226 to 229, about 2850 lines above the loop's `done`, and nothing says it at the `done` itself.

## Fixes shipped

- #993: flush inside the loop body; order check against any `PR_NUM=` assignment and the issue loop's own `done`.
- #994: one sentence per kill outcome, each pinned by the prompt test.

## Action items

- [ ] Before opening a PR whose test pins code shape, list three regressions (move, delete, rename or unquote) and run each against a copy with `KIPI_WORKER_UNDER_TEST`. Owner: Sana, next worker change. Check: the PR body names the three copies and their red output.
- [ ] Before writing prose that states what code does, grep every branch of the `if` or `case` it describes and list them in the PR body. Owner: Sana. Check: the PR body lists the branches.
- [ ] Each shape check also runs against one correct but reshaped copy (an extra top-level loop, an extra `PR_NUM=` line before the flush, a reformatted `while` header) that must stay green, so a check that is red on correct code shows before review. Owner: Sana, next worker change. Check: the PR body names the reshaped copy and its green output.
- [ ] The piped issue loop in `linear-worker.sh` gets a why-comment on the line above the issue loop's `done` saying statements after it cannot see the loop's variables. Owner: Sana, with ASK-6423 (same file). Check: `grep -c "statements after this done" q-system/.q-system/scripts/linear-worker.sh` returns 1 (it returns 0 today; the existing comments at lines 226 to 229 and 539 use other words and sit far from `done`).
- [ ] Make the mutant list executable, because the 2026-11-25 lesson was prose and recurred: spillover sp-12237976. Owner: Sana. Check: the spillover is promoted to a ticket with a DoR.

## Recurrence

Same structural cause as `rca-pr881-round3-fixture-order-2026-11-25.md` root cause #1: "The round 2 fix proved only its own mutant". Its lesson ("re-run every existing mutant of that file") was a written habit. Nine days later it did not hold, on a different file and a different author session. A habit that failed twice is not a fix. The executable version is sp-12237976.

## Lessons

- A presence check proves the line exists. It does not prove the line runs at the right time. Test the order and the branch.
- One killed mutant proves the check can fail once. List the likely breaks and kill each.
