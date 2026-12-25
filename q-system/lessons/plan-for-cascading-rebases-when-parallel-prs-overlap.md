---
id: plan-for-cascading-rebases-when-parallel-prs-overlap
kind: methodology
title: Plan for cascading rebases when parallel PRs overlap
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When several open pull requests modify the same files, treat each merge to the main branch as an event that invalidates all the remaining overlapping PRs, not just the next one in line. Every merge typically reintroduces conflicts in each sibling PR and, under common branch-protection settings, dismisses existing approvals, so each one needs a rebase, conflict resolution, a fresh test run, and another review pass.

How to apply:
1. Before opening or scheduling parallel work, check for file overlap between the planned changes. If the PRs are independent, merge them freely; this cost does not apply.
2. If they overlap, estimate the cost explicitly: roughly (number of remaining overlapping PRs) x (rebase + re-review time) per merge. With N overlapping PRs merged one after another, the total work grows roughly with N squared, not N.
3. Reduce the cost where you can: sequence merges deliberately (shared foundation changes first), split common edits into a small PR that lands before the others, combine tightly coupled changes into one PR, or stack PRs on top of each other instead of branching them all from main.
4. Tell reviewers up front that re-approvals will be needed after each merge, so the delay is expected and quick to clear.
5. Rebase promptly after each merge so conflicts stay small, and re-run tests rather than trusting a clean textual merge.

The key point is to put this per-merge overhead into estimates and merge planning ahead of time, so you don't discover it one PR at a time.
