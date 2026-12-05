# RCA: PR #1018 (ASK-3950, ready cap) reached the 3-round cap, then CI went red on two defects no review round could see

**Date:** 2026-12-05
**Trigger:** round 3 of PR #1018 returned APPROVE WITH NITS at a2545713; `validate` then failed on that same sha, and the fix needs a push that has no reviewer verdict and no round left.
**Surface-fix commit:** c06793bc (sana/ask-3950, "a stubbed linear-sync.py runs uncapped and says so; the cap test gets a 600s budget")
**Structural-fix commit:** pending (follow-up PR from spillover sp-86be2e05; see action items)

## What happened

- Round 1 was lost to my own `timeout 590` wrapper: the reviewer was killed at 590s, its aborted run still counted, and the next run was labelled round 2.
- Round 2 reviewed the pre-fix head 39afee51 while I pushed the codex P1/P2 fixes, so its three majors were a mix of fixed and live findings.
- Round 3 (delta) approved a2545713. `validate` then failed: my new test took 60s against a 60s default, and two dispatch-reachability suites stub `linear-sync.py` without `icebox_plan`.
- The fix is pushed. The reviewer status is sha-bound and absent at the new head, and the cap forbids round 4, so #1018 cannot merge.

## Surface symptom

```
RED: test-timeout (60s): q-system/.q-system/scripts/test/test-worker-ready-cap.sh
FAILED test_dispatch_reachability.py::test_no_checkout_is_reported_unreachable_not_skipped
AttributeError: module 'ls' has no attribute 'READY_CAP'
kipi/reviewer-approved  fail  no reviewer verdict at this head (floor: absent is not approved)
```

## Surface root cause

- The worker picker called `ls.READY_CAP` and `ls.icebox_plan` on a module that two other suites replace with a stub. The picker died, printed no JSON, and each suite saw an empty pick.
- The cap test runs the real worker 8 times against a fixture server at about 7s each, so it needs about 60s. The gate's default budget is 60s and I never declared `timeout_s`.

## Structural root cause

### Root cause #1: I ran only the new test and one named neighbour, and the neighbour was chosen by name, not by who loads the changed module

type: missing-test

The change added a hard dependency to `linear-worker.sh` on two new names in `linear-sync.py`. Every suite that stubs `linear-sync.py` is a reader of that contract. I picked `test-worker-priority-order.sh` because its subject matched. A grep of the tests for `linear-sync.py` copies would have named both failing suites before the first push. The CI gate runs 296 of 451 declared tests on a size-L change, so it found what a budget of two files could not.

### Root cause #2: a review round was spent on a wrapper timeout and another on a head that was already stale

type: process-gap

`timeout 590` around `pr-review-agent.sh` (bounded at 2400s) killed a live review, and an aborted review counts. Round 2 then ran 28 minutes against a sha I had already superseded. Two of three rounds went on code that no longer existed, which left one delta round for the whole fix set, and the CI fix has no round at all.

### Root cause #3: the approval is bound to a sha and the cap is bound to a count, with no path for a CI-only fix after the last round

type: implicit-contract

`kipi/reviewer-approved` is posted per head sha, and `pr-review-agent.sh` refuses past the cap. A fix that CI forces after round 3 therefore lands as an unmergeable head. That is intended for code changes. It also catches a 6-line guard and a timeout declaration.

## Contributing factors

- The 3-round cap and the sha-bound approval are each correct alone; together they leave no path for a CI-only fix.
- The CI gate sizes its test selection by change size (296 of 451), which my local budget did not mirror.
- The reviewer takes 10 to 28 minutes a round, so a push during a round is easy to make and expensive.

## Fixes shipped

- linear-worker.sh: a linear-sync.py without icebox_plan makes the pick run uncapped and prints a WARNING line, never a silent pass.
- expected_tests entry for test-worker-ready-cap.sh declares timeout_s 600.

## Lessons

- A changed module's stub-holders are its readers: grep for them before the first push.
- Never wrap a reviewer run in timeout; an aborted review spends a round.
- Do not push mid-round when the round reviews a detached sha, unless the push is the fix for what that round will report.

## Verification

- `test-worker-ready-cap.sh`: 14 passed, 0 failed, 60s locally (red on origin/main: 215 picks, 7 of 8 checks failed at the first draft).
- `test_dispatch_reachability.py` + `test_dispatch_alias_reachability.py`: 6 passed after the fix, 3+2 failed before it.
- Not verified: `validate` on the new head (pending), and the reviewer status at the new head (absent).

## Action items

- [ ] cap-ladder.py (com.kipi.cap-ladder, every 2h) takes this capped PR: either a fresh review round is granted for the CI-only delta, or the branch moves to a new PR with a fresh round count. The decision is the ladder's, recorded on ASK-3950.
- [ ] The five review minors in spillover sp-86be2e05 ship in that follow-up: refill order (clear the date before removing the label), the `--icebox-only` usage line, a dispatch log line when the label pass prints nothing, and a bound on due-dated tickets in `icebox_plan`.
- [ ] Before any push that adds a name to a module other suites stub, grep the tests for that module's file name and run those suites (owner: sana, next change to `linear-sync.py`).
- [ ] Never wrap `pr-review-agent.sh` in `timeout`; run it with `run_in_background` and wait on its RC line (owner: sana; same lesson as the aborted-review note in agent memory).
