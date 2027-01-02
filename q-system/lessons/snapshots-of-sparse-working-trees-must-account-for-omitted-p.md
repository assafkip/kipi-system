---
id: snapshots-of-sparse-working-trees-must-account-for-omitted-p
kind: pattern
title: Snapshots of sparse working trees must account for omitted paths
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a tool captures a recovery snapshot of a working tree (auto-commit, stash-before-cleanup, pre-run backup), it often assumes every tracked path is present on disk. In a sparse or partial checkout, that assumption is false. Paths outside the sparse set either are not captured or are recorded with their previous content. The snapshot reports success but holds stale bytes, and the failure only shows when someone tries to recover from it.

How to prevent and fix it:

1. Make the contract explicit. Document, in one shared place, that a working tree may be sparse. State what a snapshot must do with paths outside the checkout: preserve their committed state, include them explicitly, or refuse to run. Do not let each snapshot builder discover this on its own.

2. Centralize snapshot construction. Route every snapshot builder through one helper that handles sparse trees correctly. This replaces per-site flags. One-off fixes at each call site drift and get missed.

3. When fixing one instance, hunt for its siblings before closing. Treat 'find every other component that does the same kind of thing' as a required step of the fix, not an optional follow-up. Search for all code that stages, commits, stashes, archives, or copies the tree. List each one in the change and either fix it or file it. If a reviewer has to point out a sibling, the search step was skipped.

4. Verify content, not status. A snapshot that says 'saved' proves nothing. After building it, compare the recorded content of changed paths against what is on disk, and fail loudly on mismatch.

5. Test in the hostile environment. Add tests that run each snapshot path inside a sparse or partial checkout, with modifications both inside and outside the sparse set. Assert that recovery restores the expected bytes.

6. Add a guard check. Use a lint or CI rule that flags any direct staging or commit call that bypasses the shared helper. That way new builders cannot reintroduce the defect.

General lesson: when the same defect appears a second time in a different component, the root cause is an unstated environmental assumption plus a fix process that repairs only the symptom site. Fix the contract, the helper, the search step, and the tests together.
