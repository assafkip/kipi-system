# RCA: Three review rounds passed a janitor that would delete work

**Date:** 2026-12-22
**Trigger:** PR 1503 was approved in round 3. A second review with tools then ran the code and got four kinds of work deleted.
**Surface-fix commit:** none on purpose. One more exception per finding is the pattern this RCA stops.
**Structural-fix commit:** on branch sana/ask-7790-one-census, "The janitor deletes only what it has proven recoverable (ASK-7790)"
**Ticket:** ASK-7790
**Earlier RCA of this PR:** `rca-cleanup-misses-trees-2026-12-22.md`

Problem-class: C15
Whole fix: the janitor deletes a scratch folder only when every file in it is recoverable. Its exact bytes are in an object a remote has, or they were saved to the salvage store and read back. Everything else stays with a line. The live number: files no remote holds that a planned folder would lose, 9,299 on 2026-12-22, must be 0.

All times are Pacific.

## What happened

PR 1503 taught `disk_janitor.py` to clear idle folders in `/private/tmp` and the scratch of ended sessions. The third review round approved it at 8:13 PM. A review with tools then built four small layouts, ran the janitor on them, and each time it deleted work that was the only copy. Nothing was merged and no live file was lost.

## Surface symptom

The plan of the approved commit (8b3e0b226), compared file by file with what the fleet's remotes hold:

| Rule | Folders planned | Folders holding content no remote has |
|---|---|---|
| ended sessions | 1,841 | 90 |
| ticket folders | 113 | 108 |

Together that is 9,299 distinct file contents. 5,936 of them are `node_modules` files and Python byte code. The other 3,363 include 1,093 files inside a `.git`, 345 `.txt`, 309 `.out`, 205 `.py`, 132 `.sh` and 87 `.md`. The plan said nothing about any of them.

## Surface root cause

Each of the four deletes came from one condition that did not match:

| Finding | The condition | What it did not name |
|---|---|---|
| unpushed work in a clone | the remote url looks like a network url | a local path, an ssh alias, an `insteadOf` name |
| a dirty linked worktree | `.git` is a folder | `.git` as a file, a bare repo outside |
| a folder written after its release | the marker exists | time |
| an only copy | one of 19 file extensions | `.md`, `.txt`, `.csv`, `.zip`, `.eml` |

## Structural root cause

### Root cause #1: the code lists what is unsafe, and deletes the rest
type: code-defect

The default is delete. A folder survives only when a rule recognises something in it. So the set of things that can be lost is open, and every reviewer who looks finds one more. The measurement says the same thing from the other side: 108 of the 113 ticket folders it let through held content that no remote has.

### Root cause #2: no review seat ran the delete side until after round 3
type: process-gap

The lead's first guess was that root cause #1 also explains why the rounds did not end. The record says only partly. Rounds 1 and 2 each found one defect, and both were in `worktree-reaper.py`. `disk_janitor.py` did not change by one line between round 1 and round 3 (`git diff --stat 37241b290 8b3e0b226`). Round 1 (Codex, with tools) read the whole diff, 1,365 added lines over two scripts, and reported nothing on the janitor. Rounds 2 and 3 read only the change since the round before, which had no janitor code in it, and ran on a seat with no tools that wrote "I could not execute". So the approval was about a 74-line change to the other script.

### Root cause #3: one PR carried two scripts that delete
type: process-gap

The reaper's findings used up the rounds, and the janitor rode along on them.

## Is the whole fix already built?

No. `tree_fingerprint` and `orphan_archived_gate` hold the same idea for one class, trees git has lost: delete only what matches an archive that was read back. Nothing did it for scratch. The salvage store exists (`_salvage_target` in `worktree-reaper.py`) and is reused.

## Verification

The cost of the inverted rule, measured read-only on the live folders before any code was written:

- Ran `git rev-list --objects --remotes` in 33 fleet repos, got 308,828 objects in 2.6 seconds.
- Hashed every file in the 2,004 idle folders: 275,468 files, 6.65 GB, 99 seconds.
- 1,781 of the 2,004 folders hold nothing that needs a save.
- With a limit of 50 MB per folder, 7 folders stay. Each is a copy of an OpenCode home with its `node_modules`.

The four reproducers, the mutants and the live run are recorded in the PR and on the ticket.

## Contributing factors

- The first pass measured the right thing once (4,035 documents, one in no repo) and turned the answer into a list of extensions. The first RCA of this PR warned about that exact step for name patterns.
- The document check had no test of its failure branch. Turning that branch into "delete" left every test green.
- An approval from a seat with no tools is stored with the same word as one from a seat that ran the code.

## Recurrence

- `rca-cleanup-misses-trees-2026-12-22.md`: its action gave the janitor the right folders to consider. It did not say what makes a delete safe, so the janitor got a second list.
- `rca-janitor-pr841-review-capped-on-chmod-2026-11-18.md`: a gate that could not read a folder said clean. Its action was scoped to unlocking, so the default stayed "delete unless recognised".

## Fixes shipped

- One proof for the four scratch rules: hash every file, compare with what the remotes hold, save the rest, read the save back, look again, then delete only the files that were proven.
- The url check, the clone check, the worktree walk and the extension list are deleted for these rules. Files inside a `.git` are files like any other.

## Action items

- [ ] Replace the unsafe-to-delete lists of the four scratch rules with the proof, one mutant per decision. Owner: Sana, ASK-7790. Type: code
- [ ] The four reproducers run as tests in `test_disk_janitor_session_scratch.py`. Owner: Sana, ASK-7790. Type: test
- [ ] Land the reaper half in its own PR, so each script that deletes gets its own review. Owner: Sana, ASK-7790. Type: process
- [ ] Merge only on a review by a seat with tools that ran the delete side. Owner: Sana, ASK-7790. Type: gate

## After the change

- An Opus reviewer ran the new delete side at 9:15 PM Pacific on 2026-12-22. No realistic layout lost a file. It found two majors in what happens after a save: a file that cannot be unlinked got a new tar on every run, and ordinary saves could fill the store the reaper shares. Both are fixed.
- The reaper half had the same root cause. Its adversarial review found a blocker of the same kind (work in a nested repo that the list did not name), so it is being rebuilt on the same proof, loaded from `disk_janitor.py`. There is one copy.
- A second Opus reviewer attacked the change at about 10:30 PM. One deleting rule of the janitor was still outside the proof: reaper-orphans trusted an archive because the file was there and over 0 bytes, then used rmtree. It is a fifth rule on the proof now. The archive is read back by content before the proof and once more right before the delete, and the pins are read each time.

## Lessons

- For code that deletes, the default is the design. If the default is delete, the review never ends.
- A review of the change since last time says nothing about the code it did not show.
- Measure what a plan would lose, not only what it would free.
