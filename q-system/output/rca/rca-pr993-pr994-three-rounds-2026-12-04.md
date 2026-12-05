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

Six review rounds for two small worker changes. Every finding after round 1 was about a check that passed on a broken copy, or a sentence true on one branch only.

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
- A piped `while` loop runs in a subshell; a statement after `done` cannot see its variables. Nothing in the file says so next to the loop.

## Fixes shipped

- #993: flush inside the loop body; order check against any `PR_NUM=` assignment and the issue loop's own `done`.
- #994: one sentence per kill outcome, each pinned by the prompt test.

## Action items

- [ ] Before opening a PR whose test pins code shape, list three regressions (move, delete, rename or unquote) and run each against a copy with `KIPI_WORKER_UNDER_TEST`. Owner: Sana, next worker change. Check: the PR body names the three copies and their red output.
- [ ] Before writing prose that states what code does, grep every branch of the `if` or `case` it describes and list them in the PR body. Owner: Sana. Check: the PR body lists the branches.
- [ ] The piped issue loop in `linear-worker.sh` gets a why-comment at `done` saying statements after it cannot see the loop's variables. Owner: Sana, with ASK-6423 (same file). Check: `grep -n "right side of a pipe" q-system/.q-system/scripts/linear-worker.sh` matches near the loop end.

## Lessons

- A presence check proves the line exists. It does not prove the line runs at the right time. Test the order and the branch.
- One killed mutant proves the check can fail once. List the likely breaks and kill each.
