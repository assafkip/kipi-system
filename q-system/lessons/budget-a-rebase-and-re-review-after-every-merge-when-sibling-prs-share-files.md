---
id: budget-a-rebase-and-re-review-after-every-merge-when-sibling-prs-share-files
kind: pattern
title: Budget a rebase and re-review after every merge when sibling PRs share files
date: 2026-11-12
held_by: q-system/.q-system/scripts/test/test_pr_restack_review_budget.py
---

When several open PRs touch the same files, every merge to main changes the
ground under the rest. A PR can still merge cleanly while its approval was
earned against a different base, and the rebase work lands on every sibling,
not only the one that conflicted. Budget the rebase and a fresh review for each
overlapping PR as part of the merge, at roughly 15 to 20 minutes each.

How to apply:

1. After a merge, compute the files changed by that merge on main.
2. Compare them with each open PR's own changed files, measured from its merge
   base with main. A PR that shares a file is a sibling for this budget.
3. Include every sibling regardless of merge state or whether restacking is
   needed. Independent PRs cost nothing here.
4. Restack the siblings and re-review them before relying on old approvals.

Limit: file overlap predicts merge and review churn; it does not prove a
semantic conflict. Independent files can still break together at runtime.
