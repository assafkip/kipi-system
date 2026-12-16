# RCA: ASK-6893 reached the 3-round cap on PR #1098 with one valid major open

**Date:** 2026-12-11
**Trigger:** round 3 of pr-review-agent.sh on PR #1098 returned REQUEST CHANGES; the round cap (3) forbids a round 4
**Surface-fix commit:** pending (not built; the cap stops this run)
**Structural-fix commit:** pending

## What happened

PR #1098 builds new-setup-check.py and its refusals. Round 1 found 4 majors in the PR's own files, all fixed in the PR with red/green tests (bbf2cd99). Round 2 approved. Then `validate` went red on two checks the local selection did not run: job-checkouts (the new plist was in no table) and the hook fail-closed population (the new hook was unclassified). Fixing those (ee93167b) touched job-checkouts.json, a file the approved review had not covered. So the approval did not carry, round 3 ran, and it found a valid major in that fix.

## Surface symptom

```
verdict: REQUEST CHANGES
major|pinning com.kipi.new-setup-check makes the daily job grade its own origin/main worktree as the "kipi-system" repo, so the skeleton checkout is never checked and that row always passes|q-system/.q-system/job-checkouts.json:30
```

## Surface root cause

new-setup-check.py takes the skeleton from the script's own tree (parents[3] holds instance-registry.json). A pinned job runs from `~/.local/state/kipi/jobs/<label>/<ident>`, a worktree at origin/main. So its "kipi-system" row grades that worktree, not `~/projects/kipi-system`, the checkout that sessions and the global hooks load.

## Structural root cause

### Root cause #1
type: process

The commit door selected only the tests that own the changed files. Two repo-wide tests that a NEW plist and a NEW wired hook must satisfy (test-job-checkouts.py, test_hook_fail_closed_population.py) name neither file, so they ran first in CI `validate`, after round 2's approval. Their fix then needed a review round.

### Root cause #2
type: design

I picked "pinned" from the ticket's word without checking what the pinned tree means for a script that locates the skeleton from its own path. The reviewer caught it; my own check did not, because the fleet run I used to prove all-PASS ran from the shared checkout with `KIPI_SKELETON` set.

## Verification

- Round 3 review file: `~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-1098-20261211-141638.md`.
- The same check from the shared checkout, live fleet: 16 of 16 PASS, exit 0 (`KIPI_SKELETON=~/projects/kipi-system python3 q-system/.q-system/scripts/new-setup-check.py`).
- validate red on ee93167b's parent: `RED: test-failed rc=1: q-system/.q-system/scripts/test/test-job-checkouts.py` and `RED: test-failed rc=1: q-system/.q-system/scripts/test_run_type.py` (the assert named `new-setup-agent-hook.py`). Both green locally after ee93167b.

## Contributing factors

- An unapproved fleet sync ran at 21:27Z: `kipi update --dry-run` is a real apply (the CLI honours only `--dry`; the destructive-op hook exempts `--dry-run`). Captured as sp-0aba94b2 / ASK-6894 (high).
- Two reviewer misroutes cost time: without `--repo`, a chief PR number reviewed kipi-system's PR of the same number (sp-216f4951).

## Fixes shipped

None in this run. The cap stops it; the items below carry the fixes.

## Action items

- [ ] Unpin `com.kipi.new-setup-check`: take it out of `pinned` in job-checkouts.json and add a bounded `shared_exceptions` entry (reason: it must grade `~/projects/kipi-system`, the copy sessions load; ticket ASK-6893; since 2026-12-11; expires 2027-01-10). Red/green: a test that runs the check from a pinned-shaped copy and asserts the kipi-system row names `~/projects/kipi-system`. Owner: Sana, next ASK-6893 run.
- [ ] Commit-door coverage: a new `com.kipi.*.plist` selects test-job-checkouts.py, and a new hook entry in settings selects test_hook_fail_closed_population.py. Owner: Sana, captured as spillover.
- [ ] ASK-6894: the kipi CLI accepts `--dry-run` as `--dry` and refuses unknown update flags. Owner: Sana.

## Lessons

- A new plist or a new wired hook has repo-wide owners that never name it. Run those owners before asking for review, not after approval.
- A script that finds the skeleton from its own path changes meaning when run from a pinned job tree. Prove a daily job from the tree it will actually run in.

## Next step

Sana, next ASK-6893 run (`linear-worker.sh` or a session): build the unpin fix above on `sana/ask-6893`. That push is after the cap, so PR #1098 cannot merge on its current review record. Follow the round-cap procedure the reviewer prints for a post-cap head.
