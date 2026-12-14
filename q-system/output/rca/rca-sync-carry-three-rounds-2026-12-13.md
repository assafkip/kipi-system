# RCA: PR #1170 (ASK-6783) reached the 3-round review cap; each round found a new major in the sync carry

**Date:** 2026-12-13
**Trigger:** round-3 review of PR #1170 at head 6d760b28, verdict REQUEST CHANGES. Reviews: `~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-1170-20261213-{162952,165233,170336}.md`
**Surface-fix commit:** d8f2960a (round-3 major, pushed after the cap, not reviewed)
**Structural-fix commit:** none yet; see action items

## What happened

PR #1170 adds `carry_unlanded_sync` to `kipi-update.sh`: the updater's skeleton-sync commits reach origin as a `kipi-sync/<base>` branch plus a PR, never a push to main. Motivating occurrence: three consulting syncs on 2026-12-13 (0cab2f4d, d4e6ee3c, a722264e) landed only on the running checkout and broke every Stop (ASK-7042).

- Round 1 (2 majors): the carry took HEAD's blob for every path any `[no-issue: fleet updater` commit touched, so system-state and session-memory commits rode along (live consulting: `q-consult/memory/weekly/2026-W50.md`); a tree-named branch opened one more PR every day the skeleton moved.
- Round 2 (1 major, 1 minor): a dirty tracked file under an instance-owned subtree (`canonical/`) is swept into the sync commit by `git add -u` and was carried; a human commit on the open carry PR would be dropped by the next run.
- Round 3 (1 major): the round-2 human-commit guard used `git log | grep -q` under `pipefail` and a `trap "" PIPE`, so an early grep exit could read as a miss.

## Surface symptom

Round 3 repro (reviewer): the PR's own new test fails on about 1 run in 3 with `FAIL: the carry overwrote a human commit on the open PR`. Local check after the fix: 6/6 green. The round-3 code did not flake in 6 local runs, so the rate is unconfirmed here; the mechanism is real.

## Surface root cause

`kipi-update.sh` `carry_unlanded_sync`, human-commit guard: `if git log ... | grep -q -v -F MARKER`. `grep -q` exits on the first match, `git log` then writes to a closed pipe and fails, and `pipefail` makes the whole `if` false.

## Structural root cause

### Root cause #1: the carry's invariant was stated as "updater paths", not "skeleton bytes only"

type: process

The first design picked the paths to carry by commit marker. The real invariant is "nothing but bytes the skeleton shipped leaves the machine". Rounds 1 and 2 were both cases of instance content inside a path set that looked like updater work: a system-state commit, a later session commit, then a dirty owned file swept into the sync commit itself. Each round closed one producer of non-skeleton bytes, because the check was on provenance of the commit, not on the bytes. Measured at 6d760b28:

```
$ grep -c 'fleet_authored_blob\|SHIPPED_BLOB_MAP' <(sed -n '/^carry_unlanded_sync()/,/^}/p' kipi-update.sh)
0
```

The updater already has a shipped-blob question (`fleet_authored_blob`, used by the instance-ahead scan). The carry does not ask it.

### Root cause #2: the fixture did not use the real producer's paths

type: process

Round 2 found the fixture's `memory/weekly.md` at the instance root, outside every carry scope, so the "memory stays out" assertion passed for the wrong reason. The fixture was written from the description of the bug, not from where `auto-commit.py --system-state` writes.

### Root cause #3: a shell idiom that is unsafe in this script

type: code-defect

`kipi-update.sh` runs with `set -euo pipefail` and traps PIPE to "". Under that combination `cmd | grep -q` is a coin toss. Nothing in the repo blocks it.

## Verification

- Round 1 fixes: mutants `keep = sync` and single-parent commit each fail the new test (`FAIL: a synced path a founder commit also touched was carried`, `FAIL: the carry branch did not take the newer sync`).
- Round 2 fixes: mutants dropping the owned-subtree filter and the human-commit guard each fail it (`FAIL: a dirty instance-owned file swept into the sync commit was carried`, `FAIL: the carry overwrote a human commit on the open PR`).
- Round 3 fix: 6/6 green on d8f2960a. Not reviewed: the cap stopped round 4.
- Round 3 fix, negative probe (fresh agent): a 3001-commit range with one human subject in the middle, both guards under `set -euo pipefail` and `trap "" PIPE`. Old `| grep -q`: fired 0/40, missed 40/40. Captured `grep -v` (d8f2960a): fired 40/40, missed 0/40. The carry test file passes 10/10 on d8f2960a.

## Contributing factors

- The sync commit itself mislabels instance content as skeleton sync (`git add -u -- "$prefix/"` without owned excludes). Spillover sp-4a31ac63.
- Each review read only the delta since its last verdict, which is correct for cost but means a property-level gap shows one producer at a time.

## Fixes shipped

- 06b44b9f: carry function and red/green test.
- bbe11e0a: exact sync marker, scope filter, left-out count, one branch per base, fast-forward, `--repo`.
- 6d760b28: owned-subtree filter, human-commit guard.
- d8f2960a: guard reads the whole log.

## Action items

- [ ] Gate the carry on bytes, not commits: carry a path only when HEAD's blob passes `fleet_authored_blob`; owner: recorded as a comment on ASK-6783 (no new ticket, founder 2026-12-13); type: code. Not in this PR: d8f2960a closes the round-3 major, and the byte gate is a redesign of the path picker.
- [ ] Get a reviewer verdict on d8f2960a and merge PR #1170, or reopen ASK-6783 with the byte gate as its scope; owner: fresh Sana agent continuing ASK-6783; type: process
- [ ] Stage the q-system sync with owned excludes; owner: spillover sp-4a31ac63 (prd_runner promotion); type: code
- [ ] Lint `| grep -q` in scripts that set `pipefail` and trap PIPE; owner: spillover sp-e8209308 (prd_runner promotion); type: code

## Lessons

- State a data-leaving-the-machine invariant on the bytes. A commit marker is a claim about who wrote the commit, not about what is in it.
- Put fixture files where the real producer writes them, or the negative assertion proves nothing.
