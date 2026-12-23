# RCA: a recovery snapshot says "saved" and holds the old bytes in a lean tree

**Date:** 2026-12-23
**Trigger:** the adversarial review of ASK-7790 part three, before the push (1 major)
**Surface-fix commit:** pending, same pull request
**Structural-fix commit:** pending, same pull request

## What happened

ASK-7790 lets automatic copies of a repository leave out files no build needs. In such a lean tree, the Stop hook's snapshot of a paused merge is wrong. A picture edited on a left-out path is reported as saved, and the snapshot holds the version from before the edit. Expected: the edit is in the snapshot, or the hook says it is not. The defect was found before the push, so no real tree was affected by this change.

## Surface symptom

The reviewer ran the hook's own `main()` in a made-up repository with a paused merge:

```
auto-commit: git merge in progress (MERGE_HEAD); ... files are saved on refs/kipi/recovery/paused-merge/...
  on disk: EDITED   in the snapshot: a
```

With a new picture on a left-out path nothing is saved, a new source file in the same turn included:

```
(None, 'git add failed: The following paths and/or pathspecs matched paths that exist outside of your sparse-checkout definition ...')
```

## Surface root cause

`q-system/hooks/auto-commit.py` line 1565 fills a throwaway index with `read-tree HEAD` and then runs a plain `git add -A`. `read-tree HEAD` carries no skip bits, and a plain add leaves out paths outside the sparse rule. An edited file there keeps its HEAD version, a new one makes the add fail.

## Structural root cause

### Root cause #1

type: implicit-contract

Code that builds a snapshot assumes a full tree. Nothing states that a tree may be sparse, so each snapshot builder learns it alone. This is the third one: worktree-reaper.py had the same defect and was fixed in 2c83c4818 on 2026-12-21, issue_runner.py is fixed in this pull request, and auto-commit.py was still open.

### Root cause #2

type: process

The first two fixes repaired the place where the symptom showed. The search for other builders of the same kind was not part of either fix. In this pull request the first review named issue_runner.py, and the answer was one flag in one file.

### Root cause #3

type: missing-test

No test runs the hook in a sparse tree, and no check names a snapshot builder that would leave hidden paths out.

## Verification

Ran a search for every non-test file that runs `add -A` or sets `GIT_INDEX_FILE` in the repository, and read each hit that builds a snapshot of a working tree:

| Builder | In a lean tree |
|---|---|
| worktree-reaper.py `_snapshot_attempt` | right: copy of the tree's own index, `add -A --sparse` |
| issue_runner.py `_worktree_tree` | right since this pull request |
| linear-worker.sh line 650 | right: the tree's own index, `add -A --sparse` |
| verify.sh `--staged` | right: a copy of the index, no add |
| auto-commit.py `preserve_paused_turn` | wrong, this RCA |

kipi-update.sh and notes-publish.py write named paths into their index and never read the working tree. persona-reorg.py and kipi-migrate.py add in a tree of their own.

The reviewer tried the fix by hand in the same conflicted tree and got the edit, the new picture, the new source file and the untouched picture in the snapshot. `--sparse` alone is not enough: after `read-tree HEAD` it recorded the untouched picture as deleted.

The shipped fix gets a test for each of the two cases, seen red on the old line first. The results are in the pull request.

## Fourth place, found by the second seat of PR 1524

`auto-commit.py` `commit_group` runs `git add -- <files>`. In a lean tree git refuses the whole group when one file sits on a hidden path, so the visible work of that turn was not committed either, and Sana got a page that named no file. The bytes stay on disk and the worker's own commit takes them.

My first search asked for `add -A` and for `GIT_INDEX_FILE`. The defect is wider than that: any code that adds a turn's files and assumes a full tree. The second search took every `git add`, `update-index` and `read-tree` in every tracked script outside tests, 58 lines:

| Group | In a lean tree |
|---|---|
| auto-commit.py `commit_group` | wrong, fixed here |
| auto-commit.py `restore_index`, fleet-unblock.py, kipi-update.sh with `--index-info` or `--cacheinfo` | right: named entries go straight to the index |
| linear-worker.sh, issue_runner.py, `preserve_paused_turn` | right: `--sparse` |
| converge.sh, lessons-daily.sh, plugin-bump-at-merge.py, plugin-version-bump-check.py, pr-restack.py | they add receipts, lessons and manifests; a skip rule names pictures |
| kipi-update.sh, kipi-migrate.py, kipi-new-instance.sh, fleet-unblock.py, voiceloop migration | they work in a primary checkout, and lean-tree.sh marks linked trees only |
| fleet-reach-audit.py, remote-coverage-check.py, build-template-repo.sh, old probe scripts | they add in a repository they made themselves |

The guard test now names every Python hook under q-system/hooks/ that adds without `--sparse`, because a hook runs in whatever tree the session stands in. It does not read shell files.

## Contributing factors

- The reaper's comment explains the trap well, and it sits in the one file that no longer needs it.
- The hook runs before its own check for linked worktrees, so it reaches worker trees too.
- Until this change most agent trees were full, so the open place stayed quiet.

## Fixes shipped

- Surface fix: `preserve_paused_turn` starts from a copy of the tree's own index and uses `git add -A --sparse`.
- Structural fix: one test lists every Python file that runs `add -A` on an index of its own, and is red when one lacks `--sparse`.

## Action items

- [ ] Fix `preserve_paused_turn`, with one test for an edited and one for a new left-out file. owner: sana, type: code
- [ ] Test that names a snapshot builder without `--sparse`, with a made-up bad file as its own negative case. owner: sana, type: test
- [ ] `commit_group` adds with `--sparse`, with a test for a new and one for an edited left-out file, and the guard test covers the hooks. owner: sana, type: code
- [ ] Bring the fixed hook to the consulting repository with the next `kipi update`, together with lean-tree.sh. owner: sana, type: process

## Lessons

- When a defect sits in a way of doing something, search for every other place that does it before closing the first fix.
- Search for the assumption, not for the spelling of the line that broke. The first search looked for `add -A` and missed `add --`.
- A sparse tree is a normal tree here now. Code that reads a working tree through an index of its own copies that tree's index first.
