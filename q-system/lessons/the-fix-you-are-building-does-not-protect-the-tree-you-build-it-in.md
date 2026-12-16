---
id: the-fix-you-are-building-does-not-protect-the-tree-you-build-it-in
kind: pattern
title: The fix you are building does not protect the tree you build it in
date: 2026-08-19
---

Two agents working one git checkout reproduce, in the source tree, whatever race they are fixing in the data. The failure is invisible in exactly the way the shipped fix is designed to prevent: nothing is corrupt, nothing errors, and one agent's work simply is not there any more.

Observed 2026-08-19 while shipping a shared read-modify-write lock for three ledgers. Two Claude sessions were live in the same checkout without knowing it. Both diagnosed the same two defects in the same file and both wrote fixes. One session's implementation and its four tests were overwritten on disk between its patch and its `git add`; the other session's edits won the disk race. The first session then committed the second's working tree under its own commit message, describing changes it had not written, and ran the issue close sequence. Its tests exist in no commit. The lost work was, specifically, a lock implementation. The lock we shipped guards `commitments.jsonl` and `prospects.json`; nothing guarded the source tree we were editing it in.

The shape is identical to the data-layer bug: read the whole file, mutate in memory, write it back, and a concurrent writer's changes vanish with no error. Both sessions had `git` available and neither committed before editing, which is the source-tree equivalent of not taking the lock.

Two secondary failures rode along. First, attribution by timing: a subagent's runtime happened to end four seconds before the close timestamp, and that coincidence was written into an RCA as an identification. The content evidence contradicted it — the commit contained eleven tests under names one author had written, and two authors do not converge on eleven identical idiosyncratic names. Second, the diff looked clean. `git merge-base --is-ancestor` succeeded, `git fetch` was empty, and the surviving file was a strict superset of the committed one, so every ordinary staleness check said "nothing to reconcile" while a whole implementation had been discarded.

How to apply:

1. One agent per checkout. If a second agent must work the same repo, give it a git worktree. This is the only fix that acts on the cause rather than the symptom.
2. Commit before editing a file another session might touch, and commit again before walking away from it. An uncommitted edit in a shared tree is an unlocked write.
3. Attribute a commit by CONTENT, not by timing. Diff the commit against work you know you authored; identifier and test names are a fingerprint. A four-second coincidence is not an identification.
4. Suspect a lost update when a commit message describes changes its diff does not contain, or when a file's history shows an author committing work in someone else's voice.
5. `merge-base`, `fetch --dry-run` and a superset diff all pass cleanly through a lost update. Absence of a merge conflict is not evidence that nothing was discarded.
6. When you build a guard, ask what layer it protects and what layer you are standing on. A file lock does not protect the working tree, the issue state file, or the branch.
