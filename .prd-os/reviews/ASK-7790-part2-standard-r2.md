1. WHAT I RAN

All runs used throwaway sandboxes under inv/r2. "Old" is disk_janitor.py at ede05bb5b, "new" is 0facdaf60. The tree was not edited.

- Named tests (-k "pushed_clone or pack or cannot_be_read or beside_wt"): 5 passed, 5 subtests passed. -k full_store: 1 passed.
- std_attack.py, case A: a repo in T/tmplender01 with an unpushed commit in its pack, and ~/projects/app cloned from it.
  - With clone -s, and with --reference: new deletes the folder, the commit is gone from app, and no pack is in the tar. Old also deletes, but the pack is in the tar.
  - With a plain clone: new deletes, and app still has the commit. Correct.
- std_attack2.py: the same lender, with a text file committed and then removed in a later commit. New deletes it under tmp-mkdtemp and under systmp-ticket-scratch. git cat-file on that text exits 128 in app and in the unpacked tar.
- std_attack.py, case B: tmp.X is itself a dirty linked worktree, with a detached snapshot at tmp.X/wt. Old and new both delete it with no save.
- std_attack.py, case C: a clone with an unsaved file in an ignored folder inside wt/. Old and new both delete it with no save.
- std_attack.py, case D: save_dir without JANITOR_HOME, with a temporary reaper config and no storage volume. 499 MB in the store: returns the store. 501 MB: Kept skip-unsaved, "fallback ... is full (501 of 500 MB)". save_store_mb then returns None.
- Read-only on this machine: the live config has salvage_fallback_max_mb 500, and /Volumes/Storage is not mounted. The store holds 242.6 MB, 69.0 MB of it scratch saves. No repo directly under ~/projects/* or ~/projects/*/projects/* has an alternates file today.

2. FINDINGS

- blocker, q-system/.q-system/scripts/disk_janitor.py:1337 (_held_pack; its result is used at :1386, and `held` comes from held_objects at :1238)
  The only copy of committed work can be deleted with nothing saved. `held` is what the remote-tracking refs of each fleet repo reach. If a fleet repo was made with `git clone -s` or `--reference` from the temp folder, its origin IS that folder and its objects ARE that folder's pack. The pack then counts as held because of itself, is left out of the save, and is deleted. _self_remote_names leaves out only a remote that is the fleet repo itself.
  The delta causes this: at ede05bb5b the pack was in the tar. The stated limit covers such a borrower only as "saved in full", which is no longer true. It affects every rule on the proof, not only the three from Part two.
  Steps: `python3 /private/tmp/claude-501/s/356927675798/scratchpad/inv/r2/std_attack2.py`. By hand: clone a repo into T/tmplender01, commit notes.txt, commit its removal, `git repack -adq`, `git clone -s T/tmplender01 JANITOR_HOME/projects/app`, set mtimes 30 h back, run --apply --rules tmp-mkdtemp. The folder is gone, and the notes.txt blob is in neither app nor the tar.
  Likelihood: low, since no fleet repo borrows objects today. The loss is permanent when it happens.

- major, q-system/.q-system/scripts/disk_janitor.py:1536 (save_store_mb text and item 36), through save_dir and worktree-reaper.py:1027
  The total still has a limit in production, so the r1 finding is not fixed, only moved from 200 MB to 500 MB. Outside tests, save_dir calls the reaper's _salvage_target, which refuses the fallback store once all files in it reach salvage_fallback_max_mb (500). The storage volume is not mounted here, so that is the path in use, and the store is already at 242.6 MB. At 500 MB every rule on the proof keeps any folder that needs a save, and nothing empties the store.
  Two things are worse than before the delta:
  a. Scratch saves could take at most 200 MB of the shared 500. Now they can take all of it, and then worktree-reaper.py cannot salvage its own trees either.
  b. save_store_mb goes through the same check, so the size disappears from the summary exactly when the store is full.
  test_a_full_store_does_not_stop_a_save passes because JANITOR_HOME skips _salvage_target.
  Steps: case D in std_attack.py. Unset JANITOR_HOME, point KIPI_WORKTREE_REAPER_CONFIG at a config with a missing salvage_dir and a temporary salvage_fallback_dir, put a sparse 501 MB scratch__old.tar.gz there, call save_dir.

- minor (pre-existing, not counted in the verdict), q-system/.q-system/scripts/disk_janitor.py:511
  The new check in staged_snapshot_gate looks only at the folders beside wt/. Two places with git are still missed, and tmp-verify-staged deletes them after an hour with no save:
  a. tmp.X itself is a linked worktree with unsaved files (its .git is a file, so the loop skips it).
  b. A clone with unsaved files in an ignored folder inside wt/ (git_state does not count ignored paths).
  Steps: cases B and C in std_attack.py. Both shapes are rare; I did not look for them in the real temp folder.

3. VERDICT: REQUEST CHANGES
