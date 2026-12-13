# RCA: PR #1157 (instance mirror push) needed 3 review rounds plus a post-cap CI fix

**Date:** 2026-12-13
**Trigger:** review round cap (3) reached on PR #1157, then CI `validate` went red after the round-3 APPROVE
**Surface-fix commit:** b26b0ee4 (shared exception row for the new job)
**Structural-fix commit:** pending (action items below)

## What happened

PR #1157 adds `instance-mirror-push.py` and a launchd template so each instance's unpushed local commits are pushed to `refs/kipi-mirror/<branch>` on that instance's private origin (ASK-2928, ASK-6508). Round 1 returned REQUEST CHANGES with 2 majors and 2 minors. Round 2 returned APPROVE WITH NITS with a data-loss minor. Round 3 approved head 66843c48. CI `validate` then failed on a test the new code never ran locally, so the fix commit b26b0ee4 sat without a reviewer status and the PR could not merge.

## Surface symptom

Round 1 (`assafkip_kipi-system__pr-1157-20261213-145556.md`):

```
major|A plain `git commit --amend` or `pull --rebase` on an already-mirrored, still-unpushed branch makes every later run exit 1 forever ... and its commits are never mirrored|q-system/.q-system/scripts/instance-mirror-push.py:111
```

Round 2 (`...-20261213-151335.md`):

```
minor|[data-loss] An empty sha from a failed rev-parse turns the mirror push refspec into a delete refspec, removing refs/kipi-mirror/<branch> from origin while the row reports "pushed"/ok
```

After round 3, validate run 49178141046:

```
RED: test-failed rc=1: q-system/.q-system/scripts/test/test-job-checkouts.py
FAIL every exception is bounded and named: got ['com.kipi.instance-mirror-push: a committed template in neither pinned nor shared_exceptions'], want []
```

Earlier in the PR the capability gate also went RED for an undeclared test file (`test_instance_mirror_push.py`), fixed by 168909b1.

## Surface root cause

- r1: the first version pushed each local tip to one fixed ref with a plain (non-force) push. A rewound local branch (amend, rebase) is a non-fast-forward to that ref, so the push is rejected on every later run.
- r2: the round-1 fix built the refspec as `f"{sha}:{MIRROR_REF}{branch}"` from an unchecked `git rev-parse`. An empty `sha` makes `:refs/kipi-mirror/<branch>`, which git reads as delete.
- Post-r3: the new plist template was committed without a row in `q-system/.q-system/job-checkouts.json` (`pinned` or `shared_exceptions`). `test-job-checkouts.py` requires one for every committed template.
- Capability RED: a new test file was committed without its capability declaration.

## Structural root cause

### Root cause #1

The first test file pinned the happy path (a branch ahead of origin gets mirrored once). It never asserted the job's real invariant: after any ordinary local history operation (commit, amend, rebase, branch delete), the next run converges to exit 0 with the current tip mirrored. A push-to-a-ref design is only safe if that invariant holds, and nothing in the suite generated a rewind.

type: missing-test

### Root cause #2

Every `git` call goes through `subprocess.run` and the caller reads `.stdout`. Nothing forces a caller to check `returncode` before using the output as a ref name. An output that is empty on failure is a valid-looking string, and in a refspec an empty left side changes the operation from write to delete. The round-1 fix added a new caller of that pattern under time pressure and inherited the gap.

type: code-defect

### Root cause #3

Committing a launchd template carries a coupled contract (a row in `job-checkouts.json`) that lives in a different file and is checked by a different test. The local pre-push gate (`prepush-capability-gate.sh`) runs the capability gate with `--check-only`: structure and wiring, no test run. So the coupled test only ran in CI, about 11 minutes after the push, and the first push that reached CI after round 3 was the one that found it. The author ran only the new script's own test file, which is the right scope for speed and the wrong scope for coupled contracts.

type: implicit-contract

### Root cause #4

Rounds were spent on design questions (what the mirror does on a rewind) that a five-minute premortem on "what local git operations can make this push fail" would have answered before round 1. The job was written as a push script, not as a convergent sync with a stated invariant.

type: process

## Verification

- r1 major: round-3 review reran it at 66843c48: `replace_rewound_mirror` archives the old tip and moves the mirror under `--force-with-lease`; reviewer confirmed a stale lease is rejected and `test_a_failed_archive_never_moves_the_mirror` passes (13/13).
- r2 minor: round-3 review reverted only the `mirror_branch` guard in a scratch worktree and the new test failed (`assert 'ok' == 'failed'`), so the test is not vacuous.
- Post-r3: `python3 q-system/.q-system/scripts/test/test-job-checkouts.py` at b26b0ee4 printed PASS locally (commit message of b26b0ee4); CI validate on b26b0ee4 is the confirming run.

## Contributing factors

- Pre-push gate skips tests by design (speed), so a coupled-contract test has no local tripwire.
- The `job-checkouts.json` contract is not named next to the plist templates or in `install-plist.sh` usage, so a new job author learns it from CI.
- Round cap plus a required reviewer status at head means any post-cap fix, however small, needs one more review.

## Fixes shipped

- Surface fix: 9deaf4de (archive a rewound tip, lease the move), 66843c48 (`resolve_sha` with a full-sha shape check before any refspec), 168909b1 (capability declaration), b26b0ee4 (30-day shared exception row, ticket ASK-2928).
- Structural fix: pending. The invariant test for rewinds exists for this script now (`test_a_failed_archive_never_moves_the_mirror` and the rewind tests), but the coupled-contract gap (root cause #3) and the unchecked-returncode pattern (root cause #2) are open as action items.

## Recurrence

<!-- rca-recurrence-skip -->
No earlier RCA in this directory owns the coupled-test or refspec classes; the round-cap pattern recurs (rca-trim-hook-three-rounds-2026-11-12.md), but its action was about invariant-first tests, which root cause #1 repeats as a lesson, not a failed action.

## Action items

- [ ] Pre-push gate: when the push adds a file matching a coupled-contract rule (new `com.kipi.*.plist` template), run the coupled test (`test-job-checkouts.py`) locally, not only structure checks (spillover sp-25e76876) — owner: sana — type: gate
- [ ] Shared git helper that raises on non-zero returncode and refuses an empty or non-40-hex sha before it reaches a refspec; adopt it in scripts that build refspecs (spillover sp-9608e5e5) — owner: sana — type: code
- [ ] Name the `job-checkouts.json` requirement in `install-plist.sh --help` and the plist template header — owner: sana — type: doc
- [ ] Before review round 1 on any job that pushes refs, write the convergence invariant (every ordinary local git op, next run exits 0) as the first test — owner: sana — type: process

## Lessons

- A push job is a sync job. Write its convergence invariant first; the rewind major was that invariant missing.
- An empty string from a failed git call is a valid refspec that deletes. Check returncode before building a ref.
- A new launchd template has a contract in another file. Run the tests that read that file, not only your own.
