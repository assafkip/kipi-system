# RCA: the DSSE verify-time scope check hit the 3-round review cap (2026-12-12)

**Date:** 2026-12-12
**Trigger:** PR #1122 (ASK-2130) round 3 returned REQUEST CHANGES at head 7231b512. The cap is 3 rounds, so no round 4.
**Owner:** Sana. **Next actor:** `linear-worker.sh` (ASK-2130, owner:sana), continuing branch `sana/ask-2130`.

## Short answer

Each round found a real case where "the paths changed since approve" is not "the paths this issue changed". I fixed the case each round named instead of deriving the attribution rule once. Three rounds, three patches to one question.

## What happened

- Round 1: a mid-issue merge of origin/main and the pre-commit `plugin.json` bump were refused as strays. A reload left no scope base. Fixed.
- Round 2: the upstream skip hardcoded `origin/main`, and 8 fleet repos use another default branch. Close did not re-run the check. Fixed.
- Round 3: the upstream skip runs only when the scope base is an ancestor of the merge-base. A branch that already carries a commit at approve (a reload, issue 2..N on one branch, a rework round) has a base that is not an ancestor of the merge-base. So main's incoming paths are still reported as strays, and verify and close refuse.

## Surface symptom

`issue_runner.py verify` refuses with main's files listed as "not in allowed_files" after a `git merge origin/<default>`, on a branch that had a commit before approve.

## Surface root cause

`_upstream_paths` (plugins/kipi-dsse/scripts/issue_runner.py, about line 1433) computes `git diff base mb` only when `base` is an ancestor of `mb = merge-base(HEAD, upstream)`. When the branch diverged before approve, `base` is not an ancestor, and the function returns an empty set.

## Structural root cause

type: implicit-contract

The check measures "changed since a snapshot", and the property wanted is "authored by this issue". Every case the reviewer found is a writer other than the issue that also moves the snapshot diff: main through a merge, the version-bump hook, a reload. I patched writers one at a time. That is the "N patches mean a missing single authority" pattern. The authority is the upstream side of the diff, computed once, the same way for every branch shape.

## The fix for the next run

1. Main's side, for any branch shape: `upstream_paths = names(git diff merge-base(base, U) merge-base(HEAD, U))`, where U is the remote default branch (`origin/HEAD`, then main, then master). This is what main changed between the point the issue's base had reached on main and the point HEAD has reached now. It needs no ancestry condition.
2. Red first, in `test_verify_scope_diff.py`: a fixture with one branch commit before approve, then main moves, then the branch merges main. Verify must pass. A stray file must still refuse. The 10 current tests stay as controls.
3. Run `test_verify_scope_diff.py` and the covering DSSE suites (211 passed at round 3's head), then a fresh review on a new PR or after a cap reset. Never a 4th round on #1122.

## Verification

- At round 3's head: `test_verify_scope_diff.py` 10 passed, covering DSSE suites 211 passed. Round 3 found a branch shape no test covered, which the red-first test above adds.
- The fix cannot be called done until the round-3 shape is red on head 7231b512 and green after.

## Contributing factors

- Each round's test covered only the case that round named, so the next shape stayed invisible.
- The default-branch assumption and the ancestry assumption are one mistake made twice: a hidden premise about the branch's shape.

## Fixes shipped

- None merged. PR #1122 is draft at 7231b512 and is not armed. Shipped on the branch: approve records `scope_base`, verify and close compare the diff to `allowed_files`, the upstream skip reads the remote default branch, and the plugin-bump allowance.

## Lessons

- Before patching a diff-attribution check, list every writer that moves the diff: the issue, main through a merge, hooks, reloads, branch history from before approve. Derive one rule that covers all of them, then test each writer once.
- A premise about branch shape (default name, ancestry) needs its own negative test, or the review finds it one round at a time.

## Action items

- [ ] linear-worker.sh: implement fix 1 with the red-first test in 2, on `sana/ask-2130` or a fresh branch off origin/main.
- [ ] linear-worker.sh: open a new PR, or reset the round count by the reviewer's own rule. #1122 stays draft and is never armed at its current head.
- [ ] Sana: when it merges, record the live proof on ASK-2130. The DSSE runner loads from the instance `plugins/kipi-dsse`, delivered by the fleet sync.
