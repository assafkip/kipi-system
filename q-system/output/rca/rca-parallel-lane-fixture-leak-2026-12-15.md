# RCA: PR #1216 validate went red after review round 3 approved, on two dispatch suites the PR did not change

**Date:** 2026-12-15
**Trigger:** CI `validate` (capability gate) on head 0076c49c, after the reviewer's round 3 APPROVE
**Surface-fix commit:** d139964d
**Structural-fix commit:** pending

## What happened

PR #1216 (ASK-7123) had `validate` green on its first head, 8b636262. After review round 1, the fix commit and round 3 APPROVE, `validate` on 0076c49c failed in `test-dispatch-disk-floor.sh` case 4 and `test-dispatch-fill-verdict.sh` case 2. The PR changed neither suite. Both pass on their own, locally and on the first head. The approved head could not merge, and the round cap (3) was already spent.

## Surface symptom

From the CI log (validate run on 0076c49c):

```
RED: test-failed rc=1: q-system/.q-system/scripts/test/test-dispatch-disk-floor.sh
  FAIL case 4: over the floor dispatches as before
       kipi=0 reaper=0 floor-pages=0 log:
RED: test-failed rc=1: q-system/.q-system/scripts/test/test-dispatch-fill-verdict.sh
  FAIL 2: no verdict unless asked
  ... log: ... skip: 1 converge run(s) live ...
capability-gate: RED (2)
```

## Surface root cause

`test-dispatch-per-repo-concurrency.sh` spawns fake converge runs with the argv `FIXTURETAG converge.sh --issue ASK-n`. The dispatcher's `live_converges` counts live runs with `pgrep -f "converge\.sh --issue"` over the whole machine's process table. The per-repo suite scopes its own count to `FIXTURETAG converge`. The other dispatch suites use the default pattern, so when they ran at the same moment they counted the per-repo fakes as live runs and stopped with "skip: 1 converge run(s) live". This PR added case 13, which holds three more fakes alive, so the overlap window grew.

## Structural root cause

### Root cause #1
type: implicit-contract

The suite only scopes its process-table count in one direction. It protects its own counts from foreign processes (the FIXTURETAG pattern), but not foreign suites' counts from its fakes. Nothing states or checks that a suite's fixtures must be invisible to the dispatcher's default pattern.

### Root cause #2
type: environmental-trigger

The capability gate runs declared tests concurrently in a ThreadPoolExecutor (`capability-gate.py` line 850). Suites that read global machine state (the process table) race each other. Whether a run goes red depends on scheduling, which is why head 8b636262, with the same case 13, passed.

### Root cause #3
type: process

The local runs before push ran the dispatch suites in parallel batches with no overlap timing like CI's. The local capability gate run on this Mac was swamped by unrelated timeouts (22 test-timeout under load), so it gave no clean signal on this pair.

## Verification

- The old fixture shape is counted by the default pattern, and the new one is not. I spawned one of each and ran `pgrep -f 'converge\.sh --issue ASK-99x'`. Result: `default pattern sees old shape: 1  new shape: 0  suite pattern sees new: 1`.
- I ran the three suites concurrently on d139964d (per-repo, fill-verdict, disk-floor). All three returned rc=0. During the per-repo run, the default pattern saw 0 processes.
- CI `validate` on the pushed head: pending at the time of writing.

## Contributing factors

- Global-state suites run concurrently with no isolation of the process table.
- The default `LIVE_PATTERN` is broad enough to match any argv containing `converge.sh --issue`, including fixtures.
- The race is timing-dependent, so one green run on the first head read as proof.

## Fixes shipped

- Surface fix: per-repo fixture argv renamed to `FIXTURETAG converge-fixture --issue ...` (d139964d).
- Structural fix: pending (see action items).

## Action items

- [ ] Add a test-time check that no suite under q-system/.q-system/scripts/test spawns an argv matching the dispatcher's default `LIVE_PATTERN` — owner: sana — type: test
- [ ] Mark process-table-reading suites as serial in the capability gate's runner, or give each a unique `KIPI_DISPATCH_LIVE_PATTERN` — owner: sana — type: gate
- [ ] Merge PR #1216 through cap-ladder's approvedmoved delta review — owner: cap-ladder (com.kipi.cap-ladder) — type: process

## Lessons

- A fixture that is hermetic for its own suite can still leak into the others. Scope a fake by its name, not only by your own counter.
- A green CI run on a timing race is one sample. Run the suites that share global state together before calling a change clean.
