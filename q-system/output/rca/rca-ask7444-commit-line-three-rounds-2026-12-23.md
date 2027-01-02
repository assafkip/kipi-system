# RCA: the commit line PR used three review rounds, and a hung leftover can still hold the lock for good

**Date:** 2026-12-23
**Trigger:** PR #1551 (ASK-7444) round 3 came back REQUEST CHANGES on head c3fe2df11. Three rounds is the cap, so a fresh agent takes the next one.
**Surface-fix commit:** pending
**Structural-fix commit:** pending

## What happened

PR #1551 makes commits wait for `verify.flock` in the order they came, and drops the 60 minute limit on waiters. In exchange the running side must always end. `verify-holder-limit.py` was extended to end also what a killed verify leaves behind. It misses one case: a leftover that lost its parent before the watcher made a list of processes. That leftover keeps the lock, and no waiter has a limit any more, so every later run on the machine waits without end.

- Round 1 (Codex, whole PR): one major. `pr_verify.py` had its own 3600 s limit that counted the wait. Fixed in b230e1d7d.
- Round 2 (Kimi on Bedrock, no file tools): approved.
- Round 3 (Kimi, whole PR again): one major, the leftover above. It was in the code since round 1.

## Surface symptom

A run on a private lock folder, limit 20 s, the verify ended right after it started its child:

```
watcher says:
leftover: ALIVE after the limit
next run rc=75
```

The watcher wrote nothing. The next run was refused only because this check set its own wait limit of 2 s.

## Surface root cause

`main()` in `verify-holder-limit.py` finds leftovers from lists of the process tree, taken every 10 s. Two ways out of the lists:

- The verify is gone before the first list: `if root not in rows: return 0` ends the watcher, silently. This is the case reproduced above.
- A child starts and loses its parent between two lists: it is in no list, so no signal reaches it.

## Structural root cause

### Root cause #1

type: code-defect

The watcher asks "what did this verify start?" and answers from samples in time. The question that matters is "who has the lock now?". A sample can always miss something, so a shorter interval makes the gap smaller and never closes it. The three rounds of 2026-12-16 on the same script had the same shape: a second process tried to keep its picture of the lock equal to the real one.

### Root cause #2

type: missing-test

Test case 22 sleeps 2 s before it ends the verify, long enough for several lists. The gap was known: the docstring says "one that started and lost its parent between two lists is not seen". It was written down as a limit, in the same change that removed the waiters' own limit and so made the gap dangerous.

### Root cause #3

type: process

Round 3 was spent on a merge and not on a change. Every PR of ASK-7444 rewrites one file, `.prd-os/issues/ASK-7444.md`. #1547 merged while #1551 waited for GitHub, the spec conflicted, and the merge changed the PR's own diff. So the approval did not carry and the whole PR was read again.

## Verification

The gap: ran `gap.sh` on c3fe2df11, got the output above.

A way to name the holders exactly: the position in an open file is shared by all who inherited the descriptor, and by nobody who opened the file itself. With the position set to the runner's pid, `lsof -n -P -o -F po <lock>` gave, for runner 10393, its orphan 10827 and a waiter 10868:

```
p10393  o0t10393
p10827  o0t10393
p10868  o0t0
```

`lsof` took 0.9 s at the load of that moment. The fix built on it is not written yet, so it is not verified.

What holds on c3fe2df11: `test-verify-throttle.sh` 33 of 33, 7 of 7 mutants red, old and new copies on one lock in five rounds with no overlap and nobody stuck, `validate` green on b230e1d7d.

## Contributing factors

- Both Codex logins failed in rounds 2 and 3 (the first one is out of credits). The reviewer that filled in had no file or command tools and said so in its approval.
- The first shape of the PR left the `pr_verify.py` fix in #1526, which cost round 1.

## Fixes shipped

- Surface fix: in PR #1551, not merged yet. A waiter that finds a run past the limit asks the kernel who has the lock and ends those processes.
- Structural fix: in PR #1551, not merged yet. The watcher and the ordered line are gone. The one that waits is the one that ends a hung run, so there is no second process that can die, or miss a process, while others wait.

Why the PR got smaller and did not get the watcher fix below:

- Since 6:25 PM PT a commit on a PR branch in kipi-system and consulting leaves its tests to GitHub and never takes the lock. Chief has no lock. From 6:44 to 7:04 PM PT two commits held the lock and none waited for it, so an order for waiters has nothing left to put in order.
- A watcher beside the run dies with the job's process group. A leftover in another group would then keep the lock with nobody to end it: the same finding again in round 4.
- `lsof` lists each process that has the lock file open for writing. A waiter is `verify-throttle.sh` itself, so its command names the lock file. A run and what it started do not. That also holds for older copies in other worktrees, which would never set the file position.

An independent read of b01912216 by an agent with tools found four more, each with a run that shows it. Fixed in the next commit:

- After the hung suite the run went on with the next one. Two minutes later it got a hard kill, with no word why. `verify.sh` now stops at the check the clock ended.
- With no line in the log (a full disk) the run was ended all the same and read as red. Now no line means no signal.
- A suite that was red before the clock was reported as "nothing was checked". It is a red again.
- `pr_verify.py` wrote a red receipt for a run that checked nothing. It now writes none.

Known limit: what a test starts through Python does not hold the lock. If it hangs after its test was ended, it runs on beside the next verify. The lock is free, the load is not.

## Recurrence

<!-- rca-recurrence-skip -->

The RCA of 2026-12-16 made the lock holder and the verify one process. That still holds. This gap is in the watcher added by ASK-7444.

## Action items

- [x] The waiter ends a run past the limit, holders named by `lsof`. No watcher, no line. Owner: Sana on #1551, type: code
- [x] The leftover case with no sleep before the run is killed: case 14 of `test-verify-throttle.sh`. Owner: Sana on #1551, type: test
- [x] The ended run tells its caller "nothing was checked": `verify.sh` reads `verify-ended.log`, tested in `test_tests_on_github.py` for a run that has the lock and for one suite that has it. Owner: Sana on #1551, type: code
- [ ] Merge main into #1526 after #1508 and #1551, and drop the parts #1551 carries. Owner: Sana on #1526, type: code

## Lessons

- Before a fourth round on a mechanism, measure who still uses it. The users had left while the rounds ran.
- When a limit is removed on one side, every known gap on the other side stops being acceptable in the same change.
- To learn who has a kernel lock, ask the kernel. Do not rebuild the answer from a process tree.
- A sleep in a test that steps over a race hides the race.
- A fixture with one suite cannot show what a run does after the suite that was ended.
