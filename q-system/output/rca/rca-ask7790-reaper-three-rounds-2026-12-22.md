# RCA: three review rounds on the worktree reaper, and round 3 still found ways to lose work

**Date:** 2026-12-22
**Trigger:** The adversarial round on PR 1505 returned REQUEST CHANGES with 1 blocker, 9 majors and 6 minors. It was round 3 of 3.
**Surface-fix commit:** pending
**Structural-fix commit:** pending
Problem-class: C15
Whole fix: a removal needs proof that every byte in the tree is held elsewhere, from one walk of the disk, in place of a list of known hazards

## What happened

PR 1505 makes the reaper see every linked tree. Before a removal it also saves more than it used to. Round 1 found two faults and both were fixed. Round 2 approved. Round 3 asked one question, "how can this lose work", and found more than ten ways.

The PR was not merged and the new version never ran for real. No tree was removed by it.

## Surface symptom

From the reproducers of round 3, a tree with an edited file inside a submodule:

```
WOULD REMOVE .../wt/done force = True
salvaged to ..., already on a remote
```

There is no tar and no bundle. The edit is in no saved copy.

## Surface root cause

`_nested_repos` asks `git ls-files --modified --others` which folders hold a repo. Git names a submodule there only when its HEAD has moved. An edited file inside one, a commit on a side branch of one, or a repo inside a tracked folder gets no line.

Each other finding has the same form: a state git does not mention in the one question the code asked.

## Structural root cause

### Root cause #1

type: implicit-contract

The check is a list of known hazards. It asks git a question per hazard (changed files, ignored files, flagged files, nested repos, staged versions) and removes the tree when every answer is empty. An empty answer means "nothing I asked about". The code reads it as "nothing is here".

This is the cause of C15 again, one level down. The old list of folder names said which trees exist. This list says which work exists. Both are safe only for what somebody already thought of, and each round adds a line.

### Root cause #2

type: implicit-contract

In-use and pinned checks compare path text. macOS treats two spellings of one path as the same folder, and text does not.

### Root cause #3

type: process

The adversarial round came last, after auto-merge was armed. The runner sets the size class when the issue loads, and L means an adversarial round is owed. Rounds 1 and 2 used a general review prompt. Round 2 read a fix and had no reason to look for new losses.

## Verification

The four points below are the diagnosis, made before the fix was built.

- Ran the 1505 head against the round 3 reproducers with the remove step replaced by a recorder, got: the blocker and most majors reproduce, and 6 control cases pass. Two halves are unproven and say so in the report: a partial delete by git before it reports failure, and what the janitor does with an orphan that holds a live tree.
- Compared functions by syntax tree with origin/main, got: `_nested_repos`, `_tar_nested`, `_work_idle_hours` and `held_dirs` are the same on both. The deployed job has the blocker and the in-use gaps today, for the trees its 23 patterns match.
- Checked the live disk (round 3 reviewer): no linked tree has a filled submodule today, and no path has a letter-case mismatch.
- Read the failed `validate` job, got: one RED line, the census test file was declared with runner python3 and has no main block. The declaration is corrected on this branch.

## Contributing factors

- 35 mutants were all killed. A mutant shows that a decision is tested. It cannot show a decision nobody wrote.
- The dry run on the real disk was clean, because none of these states was on the disk that evening.
- The merged-PR path has no "just cut" and no idle check, so the freshest trees get the weakest test.

## Fixes shipped

- Surface fix: none. The three-round limit was reached.
- Structural fix: one proof in front of every removal, in `worktree-reaper.py`, on PR 1505. The proof functions are `disk_janitor.py`'s, on main since a569047bf (PR 1503).
- Same class, found while landing it: a repo with no `.git` name (a bare repo or a separate git dir) went with the tree, and its worktree somewhere else broke. The proof had saved the bytes, but a list of names still decided what a repo is. The janitor now counts `HEAD` beside `objects/` as one. The reaper does not look for it, and saves a bare repo as files.
- The janitor's first real run removed a kept folder because the repo behind its link had gone a moment earlier. The reaper cannot do that: it never asks whether a link works.

## Recurrence

- `rca-cleanup-misses-trees-2026-12-22.md`: action "Save what `git status` does not show before a tree goes" failed because it added two more questions to the list (ignored files, flagged files) and left the list as the design.

## Action items

- [x] Replace the hazard list with one proof. Walk the tree on disk, not through git. Each file passes only if its bytes are in a commit a remote holds, or in the main checkout as a different file (compare inode), or in an archive read back by bytes. Anything else keeps the tree. This covers findings 1, 7, 11, 12, 15 and 16. Owner: Sana, ASK-7790. Type: code
- [x] In that walk, any `.git` entry below the top keeps the tree. Nested repos are rare, and a kept tree costs 50 MB. Owner: Sana, ASK-7790. Type: code
- [x] "Held by a remote" counts GitHub only. Every question used `--remotes`, which counts any ref under refs/remotes, so a repo cloned from a folder proved itself. The second review of the janitor follow-up found it on 2026-12-23, and 11 new test cases showed the same hole here. Owner: Sana, ASK-7790. Type: code
- [x] Then stop reading addresses, and ask GitHub about the commit. The first adversarial read of this PR changed a folder clone's address to GitHub, and a clean tree went with no record. Its 11 findings each have a test now, and all of them failed on the old code. Owner: Sana, ASK-7790.
- [x] A public certificate file is not a secret. The second adversarial read found that pip's cacert.pem kept every tree with a normal venv for ever. Its 9 findings are answered, 8 here with a test each and the memory one in the janitor lane. Owner: Sana, ASK-7790.
- [x] Keep a tree whose git folder holds a rebase, merge or autostash, or a reflog commit no ref reaches. Owner: Sana, ASK-7790. Type: code
- [x] A secret file anywhere in the tree keeps it: untracked, nested and lost trees too. Owner: Sana, ASK-7790. Type: code
- [x] Compare folders by device and inode in the in-use and pin checks. Count an open file as use. Owner: Sana, ASK-7790. Type: code
- [x] Put "just cut" and the idle wait in front of every removal path, the merged-PR path included, and let any file's write time reset the clock. Owner: Sana, ASK-7790. Type: code
- [x] Never delete a saved tar when the remove fails. Owner: Sana, ASK-7790. Type: code
- [x] A run with a broken config, no PR answers or nowhere to save exits 1. Owner: Sana, ASK-7790. Type: code
- [x] Turn the round 3 reproducers into tests first, and see them fail. They are in `~/.local/state/kipi/ask-7790-adversarial/`. Owner: Sana, ASK-7790. Type: test
- [ ] Run the adversarial round first on a change that deletes, before auto-merge is armed. Owner: Sana, ASK-7790. Type: process

## Lessons

- For code that deletes, ask "what proves this is held elsewhere", not "what might be lost". The first has an end and the second does not.
- An empty answer from a tool covers the question asked and nothing more.
- A second approval on a fix does not test the design. The round that tries to break the design goes first.
