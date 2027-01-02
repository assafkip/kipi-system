Review of ASK-7790 part two, HEAD 9b4dd2cda. The real script ran with `--apply` in sandboxes, next to a copy of origin/main's script. I edited nothing in the tree.

(One fresh Opus reviewer with tools read the whole diff and answered both the standard and the adversarial questions. This is its own report. One repo name is left out, because this repo is public.)

**I found no blocker and no major.** No layout I built makes this diff lose bytes that origin/main would have kept. Two layouts do lose git commits with no save. Both are older than this diff and unlikely on this Mac.

## Minor, new in this diff

**1. One bad `gitdir` file stops the whole run.** `disk_janitor.py:1022`, reached from `_worktree_using` at 1050.
- **Steps:** a repo in `T/tmpaaaaaaa` with `.git/worktrees/w1/gitdir` holding 60 NUL bytes.
- **Seen:** `ValueError: embedded null byte`, rc 1, no summary line. Later rules never ran, and an old `pymp-x` and `ask-1235-x` stayed. `--floor-check` crashes the same way, and a second call right after did nothing (rc 0).
- **Main:** finishes, rc 0, siblings deleted.
- **Likelihood:** low. I read 1,221 `gitdir` files in the real temp folders and none had a NUL. git files filled with NULs after a power loss are a known failure.
- **Cost:** `tmp-mkdtemp` is the first rule, so nothing gets cleaned until the file is removed by hand. Exit 1 opens a health ticket (read, not run).
- **Fix:** catch `ValueError` beside `OSError`. Worth doing before merge.

**2. A `gitdir` file can hang the run.** Line 1022.
- **Steps:** `gitdir` names a path that is a fifo.
- **Seen:** no exit after 12 s. Main finishes.
- **Cause:** the code opens any path the folder names without checking that it is a regular file. `/dev/zero` would read without end (read, not run).
- **Likelihood:** very low.

**3. A folder kept for git is missing from the summary.** Line 463, logged at 2319.
- **Steps:** `T/tmpX` holds a `.git` and a 0555 folder (the shape of a Go module cache).
- **Seen:** kept, with a log line and `skip-git=1`, but not named. Main names it under "kept for git".
- **Why it matters:** the contract says each run names the folders it keeps. The skips at 468 and from `mktemp_shell_gate` also never reach `kept_git` (read).
- **Likelihood:** plausible.

**4. A branch name can look like a secret.** `is_secret` in `prove_named`.
- **Steps:** a clone with a branch `credentials-rotation`.
- **Seen:** kept for good as `skip-secret`, because `.git/logs/refs/heads/credentials-rotation` matches `credentials*`. It is named, and nothing is lost.
- **Main:** also keeps the folder, for its git.

**5. A saved bare repo does not open as restored.**
- **Steps:** a packed bare repo (after `git gc`), saved, then extracted from its tar.
- **Seen:** `not a git repository`, because the empty `refs/` folder is not saved. After `mkdir refs`, the only-copy file read back.
- **Fix:** the limits mention empty folders, but a restore needs this step written down.

**6. Removing `tmp-verify-staged` leaves one old shape standing.**
- **Steps:** an aged `tmp.X/wt` snapshot with an ignored `.lock` file.
- **Seen:** main deletes it. Now it stays as "dirty", and nothing takes it.
- **Impact:** small. Nearly every `verify.sh` in the fleet that I could list now names the folder `verify-<suffix>`, which the old rule did not match either. One instance repo still has only the old name.

## Older than this diff (main does the same)

**7. Commits can go with a linked worktree's git dir.** `mktemp_shell_gate`, 478 to 525, plus `prune_worktrees`. The proof covers files only, and the gate asks only about HEAD.
- **Bisect:** `tmp.X/wt` with two detached local commits and a bisect running. HEAD counts as "on a ref" only through `refs/bisect/bad`, which lives in the git dir that the prune removes. Afterwards no ref held the tip, and it was gone after `git gc --prune=now`. The tar held only `wt/.git` and `wt/n`.
- **Submodule:** `tmp.X` is itself a worktree, and its submodule has an unpushed local branch. `ONE_DOWN` (1118) passes `sub/.git`. A second folder's prune then removed `.git/worktrees/tmp.X/modules/sub` and that commit.
- **Likelihood:** rare. The rule needs 7 idle days, and the low-disk run keeps any git here. I found no `.gitmodules` in the fleet repos.
- **Fix:** ignore `refs/bisect` and `refs/worktree`, and let `ONE_DOWN` pass only a git dir directly under `worktrees/`.

**8. A repo deeper than the path limit is deleted as "no git".** `git_place` (954) drops walk errors, while `rmtree` can still go that deep. Six nested 200-character folders with a repo at the bottom: deleted, no save. The new log line says `"git": false, "unread": 1`. Contrived.

**9. A fifo named `m.cpython-312.pyc` hangs `rebuilt()`** (1265). No exit after 15 s on both versions. Contrived.

## What held
- **Full clone in T/opencode:** unpushed commits, stash, dirty, untracked, annotated tag, packed, inner worktree. All 53 files were in the save, `git fsck` was clean and the stash was listed.
- **A folder vouching for itself:** a temp repo linked into `~/projects` with a GitHub address. Its `.git` was saved. A second folder with the same file went as held, and that content is in the first save.
- **GitHub address rewritten to a local path** (`insteadOf`): not counted as held, so the file was saved.
- **Repo whose worktree is outside, and a released lane holding an outside worktree:** kept and named.
- **A 110-letter Hebrew folder name:** saved and deleted normally.
- **Memory:** I saw no new large reads apart from item 2 (read only).

## Tests
I ran 74 and 49 selected tests from the two files. All passed unmutated.

| My mutants | Result |
|---|---|
| Recheck without `own_tree`; back pointer off; git never proven; git asked only at the top; contents logged after the delete; opencode git day off | 6 of 6 caught |
| Remote url read from raw config instead of resolved by git | survived |
| Plain `http://github.com` counts as GitHub | survived |

- The first survivor matters more: no test I ran pins a GitHub address rewritten to another place. The code handles it today.
- The last mutant, on the full-disk state, did not finish.

VERDICT: APPROVE
