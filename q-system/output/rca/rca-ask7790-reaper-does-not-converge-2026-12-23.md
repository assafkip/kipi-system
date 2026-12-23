# RCA: the worktree cleanup PR used up three review rounds a second time

**Date:** 2026-12-23
**Trigger:** Third adversarial read of PR 1505 at 9bf389161 returned REQUEST CHANGES (1 major, 6 minors).
**Surface-fix commit:** none, the false secret keeps are an accepted limit
**Structural-fix commit:** 9fe9d7798 on PR 1505
Problem-class: C15
Whole fix: a file stays unsaved only when it is HEAD's own at that path or the main checkout's, and everything else is saved; the limits are written down before the review. Proof: `problem_classes.py number C15` (now 15, must reach 0) and one real run that removes the finished trees.

## What happened

PR 1505 lets the reaper see every linked tree and saves what only a tree holds. Three reads found 11, 9 and 7 problems. The code grew to 2,669 lines and the diff to 3,561 added lines. Nothing was merged, so the deployed job still sees 40 of the 110 trees.

## Surface symptom

Round 2, finding 1, and round 3, finding 1, are one sentence with another file name:

```
round 2: A tree with an ordinary virtualenv is never removed.            (cacert.pem)
round 3: A tree whose virtualenv holds Google's auth library is never removed.  (credentials.py)
```

## Surface root cause

Each round's findings sit in lines the round before had added. `git blame` at each reviewed commit: all 10 lines checked in round 1 come from this PR. In round 2, 3 of 7 come from the commit that answered round 1. In round 3, 4 of 9 come from the commit that answered round 2, and only 2 of 9 are from main.

## Structural root cause

### Root cause #1: the code asks an open question

type: implicit-contract

The proof asks "are these bytes held anywhere". Anywhere has no end: another path, an old commit, a private ref, a remote, a pack, the index. Each place needed its own rule, and each rule has an edge the next read finds. The question "is this file HEAD's own at this path" has one answer per file and no edges to add.

### Root cause #2: the spec promises without a limit, in both directions

type: process

Five of the seven findings in round 3 (1, 2, 3, 4, 7) quote a spec sentence that an earlier round had added, such as "a chain of links and another letter case count". A promise with no limit is a new finding waiting.

The brief for this lane said that "keep the tree and say why" would do in place of more code. That is half of it. Three of the four majors are trees that WERE kept, with the reason in the log (a file over 100 MB, cacert.pem, credentials.py). Keeping is only an answer when the spec says which keeps are accepted. Nobody had written that.

### Root cause #3: no rule had to show that its case exists

type: missing-test

A read-only census of all 110 trees in 13 repos, 2026-12-23:

| The rewrite has code for | Trees today |
|---|---|
| Links or hooks that lead into a tree | 0 |
| A repo or a tree inside a tree, a bare repo | 0 |
| Copied, moved or lost trees | 0 (7 lost ones on 2026-12-21) |
| Shallow repos, grafts, replace refs, clean filters | 0 |
| A secret-looking file nothing else holds | 0 |
| A public .pem | 1, and it is pinned |
| Odd characters in the path, unknown names in the git folder | 0 |
| Files git is told not to look at (sparse checkouts) | 11 |
| A staged version that is not on disk | 2 |
| A commit only the tree's reflog names | 2 |

## Verification

- Ran both dry runs on the real disk, got: branch removes 14, keeps 50, 46 pinned; deployed removes 3, keeps 37. The wider census is what frees the disk. The special cases freed nothing and held nothing.
- Ran the census script over every tree, got the table above.
- Searched origin/main for the whole fix already built (`HEAD's own at that path`, `ls-tree` in the reaper and the janitor), got no match. Control term `kipi-salvage` matches in 6 files. It is not built.

## Contributing factors

- The review brief asked for "a state in which it loses work" and named no population, so a state no tree has ever been in counted the same as one on the disk.
- The bundle was treated as the save. A commit is in the repo's own store before and after a tree goes, so a ref is the save. The bundle's own proof brought four findings.
- The first RCA replaced a list of hazards with a proof, then the proof got a list of places.

## Fixes shipped

- Surface fix: none. The two false secret keeps are an accepted limit, not a rule to extend.
- Structural fix: 9fe9d7798 on PR 1505. worktree-reaper.py went from 2,669 lines to about 2,120 (main has 1,818), and the census tests from 1,681 to about 1,270.

## Recurrence

- `rca-ask7790-reaper-three-rounds-2026-12-22.md`: action "Replace the hazard list with one proof" failed because the proof looked bytes up in every place they could be, so the list came back as places.
- Same RCA: action "Held by a remote counts GitHub only" failed to end it because every ref, folder clone and test of what a remote holds stayed one more question to answer. Now only HEAD is asked about, and GitHub answers.
- Same RCA: action "A public certificate file is not a secret" failed because one name (cacert.pem, which pip puts in every venv) got a rule, and credentials.py was the next name in round 3. Now the keep is an accepted limit.
- Same RCA: action "Keep a tree whose git folder holds a rebase, merge or autostash, or a reflog commit no ref reaches" failed because a tag is no commit, and each amend kept its tree for ever. Now those commits are saved.
- Same RCA: action "A secret file anywhere in the tree keeps it, untracked, nested and lost trees too" held, and it caused the false keeps, because nobody wrote down that such a keep is accepted.

## Action items

- [x] Replace the lookup with one comparison per file: HEAD's own at this path, or the main checkout's, or saved. Owner: Sana, ASK-7790. Type: code
- [x] One salvage ref holds HEAD, the index and the commits only this tree names. The bundle is a second copy and proves nothing. Owner: Sana, ASK-7790. Type: code
- [x] Remove each rule that hits no tree and stops no loss. Owner: Sana, ASK-7790. Type: code
- [x] Write the accepted limits in the spec and in the review brief, before the review. Owner: Sana, ASK-7790. Type: process
- [ ] Report lines before and after, and the real run. Owner: Sana, ASK-7790. Type: process

## Lessons

- A deletion check should compare with one named copy. Searching for any copy has no end.
- A keep needs a written limit just as a removal needs a proof, or the reviewer decides it again each round.
- Count the real cases before writing a rule for one.
