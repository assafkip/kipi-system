Review of ede05bb5b (ASK-7790 part two). Real script, sandboxed. "Old" = the origin/main script on the same layout.
Harness: /private/tmp/claude-501/s/356927675798/scratchpad/inv/rev-adversarial/attack.py. Run `python3 -B attack.py <layout>`; set `SCRIPT=$PWD/old/disk_janitor.py` for the old version.

## 1. Layouts tried

Deleted, and every file and link was byte-equal in one save tar:
- stash + detached commit + a nested repo inside a repo (stash_detached_nested)
- superproject with a submodule holding an unpushed commit (submodule_super)
- names with newline, tab, quote, emoji, plus hard link, broken link, fifo, and a user file named .kipi-names.tsv (odd_names)
- .git as a symlink to a store beside it (dotgit_symlink)
- bare repo as the target itself, reftable format (bare_at_top_reftable); bare repo with HEAD as a symlink (bare_head_symlink)
- borrower and lender (clone -s) in two temp folders (alternates_both_in_T)
- a separate git dir in one temp folder, its tree in another (separate_git_dir_two_folders)
- repo and its own worktree in one folder, low-disk run (wt_and_clone_low_disk)
- mirror after gc, with a tag and a stash (rebuild_from_save): the commit and stash came back from the tar. The tar holds no empty folders, so git said "not a git repository" until I made refs/ by hand. No bytes lost.

Kept, correctly:
- worktree with a relative .git link and an unreachable commit; repo whose outside worktree is recorded with a relative path
- repo in one temp folder, worktree in the next (both stay: the stated limit)
- .GIT in upper case with an unpushed commit; a closed folder beside a repo; a closed top folder hiding a repo (mode put back)

Broke or regressed (details below): share_full, staged_wt_plus_bare, staged_wt_plus_dirty_clone, separate_git_dir_split, moved_worktree, outside_worktree_shut, alternates_lender, shell_worktree_plus_clone, shell_worktree_with_submodule, big_pushed_clone, secret_in_git_fixture, closed_file_in_git_fixture.

I found no case where one of the three named rules deleted git data without a full save. A clean linked worktree on its own still goes unsaved, as item 32 says.

## 2. FINDINGS

**F1. major. q-system/.q-system/scripts/disk_janitor.py:1510 (reached through the new `proven=PROVEN_IF_GIT` at :1699, :1716, :1750). The three rules now spend a save budget that nothing refills. Once it is full, they stop reclaiming any folder that holds git.**
- All scratch tars share 200 MB (SAVE_SHARE_BYTES). Item 20 of the spec says nothing prunes the store, and I found no code that does. Part two routes leaked test repos into it and does not list this among its limits.
- When it fills, the older proof rules (ticket scratch, session scratch, pytest runs) stop too for anything that needs a save, because they share the same 200 MB.
- Reproduce: `attack.py share_full` puts 200 MB of scratch tars in the store, plus one small idle repo under each rule. New: all three stay ("scratch saves hold 200.0 MB of the 200 MB"). Old: all three go.
- Measured on this machine, read-only: the store already holds 202 scratch tars, 25.6 MB, all dated Dec 23. The Storage volume is not mounted, so saves land on the internal disk, where the cap applies. The git folders standing now (1.5 days' worth) would add about 46 MB: 40 MB from two opencode entries, 6 MB from 38 shell folders.
- My estimate from that is about a month until it is full, sooner if more large opencode clones appear.
- This loses no data. It needs something that removes old scratch tars, or a separate budget for these rules.

**F2. major, but pre-existing and outside the three named rules, so not counted in the verdict. disk_janitor.py:479 (staged_snapshot_gate), rule at :1738. `tmp-verify-staged` deletes a tmp.X folder with unsaved git work in it, after 1 hour.**
- The gate checks only wt/. A repo beside wt/ is never looked at. This rule matches the same names as `tmp-mktemp-shell` and runs first, so the new proof never sees the folder.
- Reproduce: `attack.py staged_wt_plus_dirty_clone` (tmp.X/wt from `git worktree add --detach`, plus tmp.X/clone with an uncommitted file, 3 hours old): deleted, no save. `staged_wt_plus_bare` (a bare repo with an unpushed commit beside wt/): same. Old does the same.
- I saw no such folder in the real temp folder today.

**F3. minor. disk_janitor.py:1070 (_worktree_using) and :1150. "A folder stays while a worktree outside it uses its repo" holds only when the repo's own list has the worktree's current, readable path.** The repo is saved in full and then deleted, and the outside tree stops working (git status rc 128), in these cases:
- `separate_git_dir_split`: the main tree is outside, its git dir (`git init --separate-git-dir`) is in the temp folder
- `moved_worktree`: the worktree was moved with mv; git status worked in it before the run
- `outside_worktree_shut`: the worktree's parent folder is mode 000
- `alternates_lender`: an outside `clone -s` borrows its objects. Not a worktree, so not in the contract's words, but the same damage
- Old deleted all four with no save, so this is better than before, not complete.

**F4. minor. disk_janitor.py:999 with :1144. A clean worktree that the shell gate vouches for is kept forever when any other git sits in the same tmp.X.** The other repo turns the proof on for the whole folder, and the proof refuses the vouched worktree. Item 32 says such a worktree "still goes without the proof, as before".
- Reproduce: `attack.py shell_worktree_plus_clone` (clean worktree on a branch + clean pushed clone) and `shell_worktree_with_submodule`. New: kept, "holds a worktree whose git dir is outside". Old: both go after 7 days.
- The reaper's configured roots do not include T/tmp.*, so I found nothing that takes them. No real folder has this shape today.

**F5. minor. disk_janitor.py:1361, :1366, :1190. Folders with git that old reclaimed and the proof now refuses on every run:**
- `big_pushed_clone`: a clean, fully pushed clone with over 50 MB of objects, under all three rules. Old opencode-tmp checked that it was pushed and took it; now it stays although the remote has everything.
- `secret_in_git_fixture`: a test folder with a repo and a .env file.
- `closed_file_in_git_fixture`: a repo beside one mode-000 file. This one is also missing from the run summary, because :1049 names only three keep reasons, so it stays silently.
- Keeping is allowed by the contract; the defect is that nothing takes them later. Real folders of these three kinds today: none.

## 3. Verdict

F1 alone drives it.

VERDICT: REQUEST CHANGES
