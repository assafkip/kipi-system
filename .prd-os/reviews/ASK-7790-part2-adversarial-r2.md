Review of ede05bb5b..0facdaf60 (ASK-7790 part two, items 36 to 39). Real script, run in sandboxes that remove themselves. "Old" = the script at ede05bb5b on the same layout.
Harness: /private/tmp/claude-501/s/356927675798/scratchpad/inv/r2/attack2.py. Run `python3 -B attack2.py <layout>`, or `python3 -B cmp.py <layout>` for new against old.

## 1. Layouts tried

Rebuilt with a real restore (save tar, then plain `git fetch`):
- restore_clean (clean pushed clone, one held pack): 0 of 51 objects missing, fsck clean, every held file byte-equal.
- restore_everything (held pack with .bitmap, .rev, .keep and multi-pack-index, a second pack only here, a loose commit, a stash, an untracked file): 0 of 61 objects missing, held files byte-equal. fsck returns 32 until the saved multi-pack-index is removed, because it names the pack that was not saved; then it is clean. No bytes lost, so not a finding.

Deleted, and every entry is in the tar or listed as held. No fetch restore was run on these:
- blob:none clone (.promisor saved, packs held) and cruft pack with a dropped commit (.pack, .idx, .rev, .mtimes all saved)
- sha256 repo: its pack is never called held, everything saved
- objects/pack in no repo, a pack that is a link, objects/pack that is itself a link: links saved as links, targets untouched
- index with a damaged last fanout word: not called held, pack saved
- plain local clone of the folder in ~/projects: the clone has its own copy, commit still there
- `clone --reference` of the folder in ~/projects, remote is the hub: works again after `git fetch`

Kept, correctly:
- pack changed after the proof, 3 ways (append, same size and mtime, new pack file): skip-changed
- repo beside wt/: two levels down, a linked worktree, a .git folder at the top, .git as a link to a store inside the folder. Old deleted all four.
- repo in a shut folder beside wt/: the repo stays, with one delete error; same as old

A link beside wt/ to a repo elsewhere: only the link goes.

Broke (below): shared_clone_in_projects, beside_wt_shapes (4 shapes), rev_and_newline_names, index_lists_only_held, fifo_pack, annotated_tag.

Not tried: thin packs (git does not leave them on disk), delta chains as a separate case.

## 2. FINDINGS

**F1. major, new in this delta. q-system/.q-system/scripts/disk_janitor.py:1337 (`_held_pack`), with the held set built at :1249-1279. Unpushed commits are deleted with no copy left when a repo in ~/projects borrows its objects from the temp folder.**
- The held set trusts `refs/remotes/*` of each fleet repo. If that repo was made with `git clone -s <temp folder>`, its "remote" is the temp folder and its objects are read out of the temp folder's own pack. So the pack proves itself held, is listed as "pack", and is not saved.
- After the run the commit is in no repo and not in the tar. The borrower says "fatal: bad object HEAD". No `git fetch` can bring it back, because the remote was the deleted folder.
- Old put the pack in the tar, so the commit could be rebuilt. The spec's limit says a folder whose objects a clone borrowed goes "saved in full"; that is no longer true.
- Steps (`cmp.py shared_clone_in_projects`): clone a hub to T/tmpwork0001, commit mine.txt, do not push, `git repack -ad`; `git clone -s T/tmpwork0001 ~/projects/foo`; set mtimes 30 h back; run --apply --rules tmp-mkdtemp. Then `git cat-file -e <commit>` fails in foo, in the hub and in the other fleet clone, and the tar has no .pack.
- How likely: rare. I found one borrowing clone under ~/projects today (_worktrees/ask-5448). It borrows from kipi-system, not from a temp folder, and is not in the fleet list.
- Direction for a fix: do not count a fleet repo that has objects/info/alternates, or whose remote is a local path under the folder being proven.

**F2. major, older than this delta but left open against item 38. disk_janitor.py:511-514 (`staged_snapshot_gate`). The new check looks only inside the child folders of tmp.X, so a repo at the top of tmp.X is missed, and the folder goes after 1 hour with no save.**
- Four shapes, each deleted with 0 tars: tmp.X is itself a linked worktree (.git is a file); its .git is a link to a store outside; it was cloned with --separate-git-dir; tmp.X is itself a bare repo with an unpushed commit. The first three held an uncommitted mine.txt that is gone.
- Steps (`attack2.py beside_wt_shapes`), first shape: `git worktree add -b side T/tmp.X`, write T/tmp.X/mine.txt, `git worktree add --detach T/tmp.X/wt`, mtimes 3 h back, --apply --rules tmp-verify-staged,tmp-mktemp-shell.
- How likely: rare. Old does the same.
- Related fact: verify.sh in this tree now names its tree `verify-<tmp name>` (verify.sh:145), not `wt`, so a match of this rule is no longer a snapshot made by this verify.sh.

**F3. minor, new. disk_janitor.py:1340 (PACK_FILE_RE) and :1331-1337. Files get the word "pack" although nothing checked their bytes, and they go unsaved.**
- `.rev` is never read: a pack-<hex>.rev with other content is lost.
- `$` in the pattern also matches before a newline: a file named "pack-<hex>.idx\n" is lost.
- The index is not checked against the pack's object count: an index that lists only the held objects, with the right pack checksum, passes while the pack holds one more commit. Git does not write such an index; I built it by hand.
- Steps: `cmp.py rev_and_newline_names index_lists_only_held`. Old saved all three.

**F4. minor, new. disk_janitor.py:1325 (also :1322). A fifo named pack-<hex>.pack beside a real .idx hangs the janitor.** `open()` waits for a writer that never comes, with no time limit. The run holds the lock, so later runs should not start until it is killed (read from take_lock, not run). Steps: `cmp.py fifo_pack`: new was still hanging at 25 s when I killed it, old finished. I know of nothing that makes such a file.

**F5. minor. disk_janitor.py:1258 with :1337. A clean pushed clone over the save limit still stays for good when the remote has an annotated tag.** The held set reads branches only, a clone's pack also holds the tag object, and one object not held keeps the whole pack. Item 37 says this clone now goes. Steps: `attack2.py annotated_tag` (limit lowered to 100 KB): skip-too-large-to-save. The local kipi-system repo has one annotated tag and 711 objects reachable only from tags; I did not check whether those tags are on GitHub. No data is lost.

## 3. Verdict

F1 alone drives it: this delta removes the only saved copy of unpushed commits in that layout.

VERDICT: REQUEST CHANGES
