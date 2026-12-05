# RCA: the worktree salvage passed 81 tests and 3 review rounds, then could not write one bundle when launchd ran it

**Date:** 2026-12-04
**Trigger:** `launchctl kickstart gui/501/com.kipi.worktree-reaper` at 00:50:24Z on 2026-12-05 (16:50 PST 12-04), the done-line's proof step for ASK-6174. No bundle was written in 10 minutes.
**Surface-fix commit:** none yet. The job fails safe: every salvage candidate is kept.
**Structural-fix commit:** pending (sp-c807d2ae, ASK-6433)

## What happened

PR #992 (merge f48be93f) gave the daily worktree reaper a salvage arm. It saves a dirty or unpushed tree as a ref plus a verified git bundle on `/Volumes/Storage`, then removes the tree. Tests, 24 mutants and 3 Opus review rounds all passed. The pinned job checkout advanced to f48be93f. The first salvage candidate's `git bundle create` then sat in `open()` of its lock file on Storage until the 600s timeout. The second candidate did the same.

## Surface symptom

- `ps`: pid 71535 `git -C .../ask-314 bundle create /Volumes/Storage/...`, etime 09:25, %CPU 0.0, state S, no child process.
- `sample 71535`: `cmd_bundle_create > create_bundle > hold_lock_file_for_update_timeout_mode > lock_file > create_tempfile_mode > open`.
- `/Volumes/Storage/ask-case-archive/worktree-salvage/*.bundle`: 0 files. ask-314 is still on disk (kept). Then pid 9227 for ask-316: the same stack.

## Surface root cause

macOS privacy control (TCC) holds the launchd job's `open()` on the external volume. Measured: `/usr/bin/python3` writing a probe file to the same folder from an interactive shell succeeded in under 1 s at 17:00 PST. `diskutil info /Volumes/Storage` reads `Protocol: USB`, `Device Location: External`. The disk is fine. The process context is what differs.

## Structural root cause

### Root cause #1: every test ran in the context that has the permission

type: environmental-trigger

All 81 tests and all 24 mutants ran from an interactive shell, against tmp dirs on the internal disk, with the second volume faked by a `_device` stub. The live dry run also ran from the shell, and a dry run never writes. No check ran the write path under launchd, the one context where it matters. The fixture made the second volume a property of `st_dev`. On this Mac, "writable by this process" is a separate property that depends on who launched the process.

### Root cause #2: no launchd job had written to an external volume before

type: implicit-contract

`grep -l Volumes/Storage ~/Library/LaunchAgents/*.plist` finds none, and no scheduled script names the path. The 2026-12-01 and 2026-12-04 salvages that wrote to Storage were run by hand, from a shell. "Storage is writable" was inherited from those runs as a fact, while it was only true for that caller.

## Verification

Ran `sample 71535 1` and got the stack under Surface symptom. Observed these lines from `ps -axo pid,etime,state,command`:

```
71535  09:25  S  git -C .../ask-314 bundle create /Volumes/Storage/ask-case-archive/worktree-salvage/...
 9227  00:13  S  git -C .../ask-316 bundle create /Volumes/Storage/ask-case-archive/worktree-salvage/...
```

- Interactive probe write: `timeout 15 /usr/bin/python3 -c "open(P,'w').write('x')"` succeeded, file present, then removed.
- Fail-safe held. ask-314 kept, 0 bundles, `refs/kipi-salvage/` holding only the in-flight tree's ref. This is the round-3 `TimeoutExpired -> _drop` path working on real state.

## Contributing factors

- `_device` is a stubbed seam in tests, so the "second volume" was never a real external disk in any test.
- The done-line's own proof step (kickstart) was the first launchd run of the new code. It came after merge, because the pinned checkout only runs origin/main.
- A TCC block does not fail. It waits, so nothing returned an error until the 600s timeout.

## Fixes shipped

- None yet beyond the fail-safe already in f48be93f.
- Captured as sp-c807d2ae (ASK-6433, owner sana): probe-write `salvage_dir` from the job with a 15s timeout before the first salvage, and fall back to an internal bundle dir bounded by `salvage_max_mb`, so no founder step is needed. Fold in sp-77fbccb9 and the PR #992 round-3 minor.

## Recurrence

<!-- rca-recurrence-skip -->

## Action items

- [ ] Ship sp-c807d2ae: launchd-context probe plus internal fallback, with a test that makes the probe hang. — owner: sana — type: code
- [ ] Any new launchd write outside $HOME gets one `launchctl kickstart` proof on a branch-pinned copy before merge, not only after. — owner: sana — type: process
- [ ] Re-run the ASK-6174 proof (kickstart, median-of-5 df before and after) once sp-c807d2ae merges, and post it on ASK-6174. — owner: sana — type: process

## Lessons

- A permission belongs to the caller, not the path. "I wrote there" proves it for my shell only.
- A test seam that fakes the environment (here `_device`) fakes away the environment's failure modes too.
- A block that waits instead of failing needs a timeout. The round-3 timeout is why this RCA reports zero data loss.
