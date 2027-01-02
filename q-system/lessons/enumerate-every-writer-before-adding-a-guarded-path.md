---
id: enumerate-every-writer-before-adding-a-guarded-path
kind: methodology
title: Enumerate every writer before adding a guarded path
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you add a path to a set of files that an integrity guard watches (for example, a tamper check, a checksum registry, or a write-protection hook), you create an implicit contract. Every code path that legitimately writes that file now needs a sanctioned way to do so, such as registering the new content, refreshing the baseline, or bypassing the check through an approved route. If you skip this, the guard fires on legitimate writes, and reviewers find the missing cases one at a time.

How to apply:
1. Before you add the path to the watch set, list every writer of it. Search for direct writes, and also for indirect writers: sync or copy operations that rewrite whole trees, installers, re-initialization on an already-initialized environment, manual registration commands, and update loops where the source can lag behind the expected baseline.
2. For each writer, decide whether it is sanctioned. If it is, make sure it registers or refreshes the guarded content. If it is not, make sure it is blocked on purpose.
3. Record the writer list in the change description so reviewers can check that it is complete, instead of discovering writers round by round.
4. Treat a guarded path whose location is resolved at runtime (from the environment, the user's home directory, or configuration) as a first-class member of the watch set, even if it is not in the static list.

Testing:
- Derive your coverage tests from the effective watch set that the guard actually enforces, not from one static list that feeds it. A test keyed to a hard-coded list will miss paths that are added dynamically or resolved at call time.
- Write a producer-side test: for every path in the effective watch set, assert that each sanctioned writer registers it after writing.
- If the watch set is assembled from several sources, expose a single function that returns the full resolved set. Have both the guard and the tests use it.

Signal to watch for: if successive review rounds each surface one more unregistered writer of the same guarded file, stop patching them one by one. Do the full writer enumeration, and add a test that checks against the complete watch set.
