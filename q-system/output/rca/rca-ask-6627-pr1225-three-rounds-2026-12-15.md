# RCA: PR #1225 (review-limit bypasses) used its 3 review rounds, and a diagnostic run corrupted the shared checkout

**Date:** 2026-12-15
**Trigger:** round 3 of the PR review returned REQUEST CHANGES; the cap for this PR is reached.
**Surface-fix commit:** pending (round 3 fix: worker compare re-spelled so `test-worker-wip-ceiling.sh` mutant 9c anchors once; pushed after round 3, not reviewed by me)
**Structural-fix commit:** pending

## What happened

PR #1225 closed three ways past the review limits. Review round 1 found three majors, round 2 two majors and a minor, round 3 one major. Separately, a diagnostic run I made with `GIT_DIR`, `GIT_INDEX_FILE` and `GIT_WORK_TREE` exported let a test fixture run git against the worktree's real repository: it wrote `core.worktree` into the shared checkout's `.git/config` and committed an `init` commit on the PR branch, which my own commit then sat on.

## Surface symptom

- `review-1225-220542.log`, `-224043.log`, `-230204.log`: `verdict: REQUEST CHANGES` three times.
- `git rev-parse --show-toplevel` in the shared checkout printed a path inside my worktree; the reviewer root guard then refused twice with "resolved review root is not a git repository root".
- `git diff --stat cb2e46c5 HEAD`: 3838 files changed, 591314 deletions.

## Surface root cause

Round 1 to 3 findings were each a reader or fixture that agreed with the old rule: the ladder computed its raise from a count the reviewer computed differently; a suite still lifted the cap with the removed env var; the worker counted per PR; a new ledger file (`.raise-used.jsonl`) was missing from the guard list; the worker ignored the ladder's raise; a second copy of the cap compare broke a mutation anchor. The corruption came from my own command setting the three `GIT_*` variables for a pytest run.

## Structural root cause

### Root cause #1
The round rule has N readers (reviewer, ladder, worker, redrive, three test fixtures) and each computes "capped" from its own inputs. A change to the rule reaches each reader one review round at a time.

type: implicit-contract

### Root cause #2
A new ledger had no census tying "files this mechanism writes" to "files the guard protects"; round 2 found it by reading. The test added afterwards (`test_every_file_the_round_helper_writes_is_on_the_guard_list`) is that census for `review-rounds.py` only.

type: missing-test

### Root cause #3
Test fixtures that run git inherit `GIT_DIR`, `GIT_INDEX_FILE` and `GIT_WORK_TREE`. Under a pre-commit hook git exports them, and `test_review_cap_state_walk.py` failed only there. Nothing in the fixture helpers scrubs them, so a run with them set acts on the outer repository.

type: environmental-trigger

## Verification

- Ran `bash test-review-round-cap.sh`: PASS (16 checks), including env var does not lift the cap, successor PR inherits the count with the marker renamed, bare raise file ignored.
- Ran `python3 -m pytest q-system/.q-system/tests/test_review_cap_bypass.py`: 55 passed.
- Ran with `origin/main`'s `pr-review-agent.sh`: the env case fails ("KIPI_REVIEW_MAX_ROUNDS=5 lifted the cap").
- Ran `bash test-worker-wip-ceiling.sh` after the re-spelling: it passes.
- Not verified: round 3 fix has had no reviewer run; the cap blocks a fourth round by me.

## Contributing factors

- The three-reader disagreement had no single function to call; the helper `review-rounds.py` became it only in round 2.
- Mutation anchors that assert "occurs exactly once" fail on any nearby edit, and no test lists which anchors a file carries.
- I ran a reproduction with exported `GIT_*` against a worktree whose git directory is the shared repository's.

## Fixes shipped

- Surface fix: the six findings above, in commits 5a69b7e4, 70a2949c and the round 3 commit.
- Structural fix: pending. The class (N readers of the round rule) is not closed: `review-redrive.py` `_this_pr_capped` still reads only its own marker (rejected as a minor: a refused review costs no model call and the refusal writes that PR's marker).

## Recurrence

<!-- rca-recurrence-skip -->

## Action items

- [ ] Route the worker, ladder and redrive cap decisions through one function in `review-rounds.py` — owner: cap-ladder.py nightly run after merge, tracked by the next ASK-6627 worker pass — type: code
- [ ] Scrub `GIT_DIR`, `GIT_INDEX_FILE`, `GIT_WORK_TREE` in the shared git fixture helpers used by the review suites — owner: sana worker pass on ASK-6627 — type: test
- [ ] Census test: every `mutation anchor` in test-worker-wip-ceiling.sh is listed with its file and count — owner: sana worker pass on ASK-6627 — type: test

## Lessons

- A rule with several readers needs one function they all call before the rule changes, not after review finds each reader.
- Never export `GIT_DIR` or `GIT_INDEX_FILE` to run a test; scrub them in the fixture instead.
- A test that asserts "exactly once" on a source line is a coupling; say so beside both lines.
