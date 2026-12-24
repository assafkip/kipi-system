# RCA: the nightly check goes red again within a day of every cleanup

**Date:** 2026-12-23
**Trigger:** `gates.yml` failed 13 of the last 14 nights; ASK-7832 counts the repeats
**Surface-fix commit:** pending (this change)
**Structural-fix commit:** pending (this change)

## What happened

ASK-7808 cleaned the separation sweep on 2026-12-21 (PR 1339). The nightly run was expected to stay green. It was red again on Dec 22 and Dec 23, with five new files in the sweep.

## Surface symptom

`python3 validate-separation.py 1 --verbose` in the Dec 23 nightly run failed two sweeps:

- `q-system/.q-system/tests/test_worktree_reaper.py` carried an instance name in a test path (PR 1536).
- `q-system/.q-system/scripts/test/test-pr-review-signal-alert.py` carried this machine's home path (PR 1308).
- Three captured logs under `q-system/.q-system/scripts/test/fixtures/` carried the same home path (PRs 1419, 1438, 1440).

## Surface root cause

Each file holds text the sweep rejects: the instance name, or an absolute home path. Real run logs and real worktree paths were copied into tests without redaction.

## Structural root cause

### Root cause #1

The sweep ran only in `gates.yml`, at night, on main. `validate.yml` could not run it, because phase 1 had no diff mode and `test_ci_workflows.py` refuses a tree-wide gate on a pull request. So a pull request that added a rejected reference merged green, and the first signal came hours later on a commit nobody was working on.

type: missing-test

### Root cause #2

The earlier fixes cleaned the files and left the entry point open. Five files came from five different pull requests, so cleaning them again would have bought about a day.

type: process

### Root cause #3

A failing step in `gates.yml` stops the steps after it. The full test directory failed first for many nights, which hid this sweep until 2026-12-21.

type: implicit-contract

### Root cause #4 (found after the merge)

The first full nightly on the merged code, run 51510360180, was still red in this step: six `.pyc` files and no source file. The nightly runs pytest before the sweep. Some tests write the instance name in two halves, and Python joins the halves when it compiles. The sweep read the compiled copies. The check by hand read tracked files only, so it could not see them.

type: implicit-contract

## Verification

Before the fix, the Dec 23 nightly run failed both sweeps and named the five files above.

After the fix, on this branch:

```
validate-separation.py --changed origin/main, planted "~/projects/ktlyst-probe" in a test file: exit 1, file named
validate-separation.py --changed origin/main, probe removed: exit 0, 0 new references, 0.3 s
test_ref_sweep_paths.py + test_ci_workflows.py + test_full_suite_doors.py: 125 passed, 1 skipped
after review round 1, test_ref_sweep_paths.py + test_ci_workflows.py: 46 passed, 1 skipped
validate run 51481373274 then failed on two things this change caused: the propagation baseline stamps the hash of validate-separation.py (restamped, findings unchanged), and a message said "someone" (reworded). A trial agent also found that one non-UTF-8 byte hid a whole file from both sweeps (fixed, with a test).
test_worktree_reaper.py -k no_layout_agents: 14 passed
test-pr-review-signal-alert.py: 0 failures
test-lessons-daily-exit.sh 12/12, test-worker-capped-pick.sh 6/6, test-worker-closed-head.sh 10/10
```

Both sweeps over all 4,440 tracked files, run by hand at f27f51479: 0 files with a hit. No pull request test holds the whole tree at zero, on purpose (review round 3): one hit on main would then turn every other pull request red. The nightly step holds it. Not yet observed: a green nightly run. That comes from the action item below.

## Contributing factors

- Captured logs are the preferred fixture style here, and nothing redacts them on the way in.
- The sweep printed counts and no file names until PR 1339, so each red night took longer to read.

## Fixes shipped

- `validate-separation.py --changed <base>`: both sweeps, limited to the diff. It fails a reference the change adds, and only prints one the base already carried. References are counted per token, so a second one beside an older one still fails.
- `validate.yml` runs it before the capability gate, so a hit shows in seconds.
- `full_suite_doors.py` and `test_ci_workflows.py` accept that one form and still refuse a phase number on a pull request.
- The five files no longer carry the rejected text.
- The sweep skips `__pycache__`. With the same six tests compiled by hand, it went from 8 hits to 0, and a plain source file is still a hit.

## Prior RCA

`rca-ask6627-separation-sweep-three-rounds-2026-12-09.md` covers the same sweep. Its actions were about one pull request and one user-scope file. None of them put the sweep on pull requests.

## Action items

- [x] Run both sweeps on a pull request's own files, from the same definitions the nightly uses. Owner: this change.
- [x] Redact the home path in the five files. No new allowlist entry. PR 374 already ruled that excluding a captured file publishes the path. Owner: this change.
- [x] After merge, start `gates.yml` by hand. Run 51510360180: four checks green, separation red on six compiled files. Owner: this session.
- [ ] Skip compiled copies in the sweep, then start `gates.yml` by hand again and confirm the step is green. Owner: this session.
- [x] `gates.yml` steps continue after a failure, so one red step stops hiding the next. Shipped in PR 1560 (ASK-7886).

## Lessons

A check that runs only at night does not stop anything. When a cleanup is followed by the same red, look for where the bad change enters, and put the check there.
