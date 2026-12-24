---
id: a-sparse-checkout-can-hide-tracked-files-from-an-unattended-commit
kind: pattern
title: A sparse checkout can hide tracked files from an unattended commit
date: 2026-11-12
held_by: q-system/hooks/test/test_auto_commit_sparse.py
---

A sparse checkout removes files from the working tree and marks their index entries skip-worktree, so an ordinary `git status` does not call them deleted. That protection is in the index, not in the sparse setting itself. A routine update that rebuilds the index with `git read-tree HEAD` drops the skip-worktree bits. The next `git add -A` sees every hidden tracked file as a deletion, and an unattended commit can remove thousands of files nobody asked it to touch.

How to apply:

1. Before an unattended writer stages a deletion, ask whether the checkout has a live sparse definition: `core.sparseCheckout` is true and the file named by `git rev-parse --git-path info/sparse-checkout` exists. Do not rely on skip-worktree bits surviving an update.
2. While sparse checkout is live, hold every tracked path that is absent from disk. Never stage or commit its absence as a deletion; report it instead. Real edits beside those paths still commit.
3. Reproduce the failure before fixing it: populate and commit a tracked folder, exclude it with `git sparse-checkout`, run `git read-tree HEAD` to model an index-rebuilding update, and run the unattended writer. It must leave every hidden path in HEAD. Keep a mixed-edit case and a non-sparse deletion control beside it.

Limit: this holds real deletions in a sparse checkout too, and leaves them for a deliberate commit. It guards the writer that applies the rule; it does not make another updater sparse-aware.
