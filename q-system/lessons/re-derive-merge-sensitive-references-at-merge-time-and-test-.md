---
id: re-derive-merge-sensitive-references-at-merge-time-and-test-
kind: methodology
title: Re-derive merge-sensitive references at merge time and test rules, not values
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: a change records a reference to the state of a shared base branch, such as a content hash, version id or snapshot pointer of a config or manifest. The reference is captured once, when the change is written, and is never recomputed. When the base branch moves and the change is updated from it, the recorded reference silently goes stale. Nothing fails. A guarding test was written against the literal captured value, so it keeps passing. Reviewers spotted the risk earlier but filed it at a non-blocking severity. Later review rounds were scoped from the original plan, not from the open findings. The change exhausted its review budget while still carrying known defects.

How to avoid it:

1. Identify implicit contracts. Any value that must match "what the base branch looks like at merge time" is a merge-time contract, not an edit-time fact. Write it down explicitly in the change description or a code comment.

2. Derive, don't hardcode. Compute the reference from the base branch automatically, in a script, a build step or a CI check. Alternatively, add a check that fails when the stored reference no longer matches the current base. Prefer mechanisms that re-run on every rebase or merge from the base branch.

3. Test the rule, not the value. A test that asserts a literal identifier exists cannot catch a broken invariant. Assert the relationship instead, for example: "the registered reference equals the hash of the base-branch version of the file" or "every base version that touched X is registered". Sanity-check the test by mutating the underlying input. The test should go red.

4. Treat "this will regress when X happens" findings as blocking. If a reviewer predicts a concrete regression path, either fix it or add a guard that fails on that path before deferring. Do not leave a predicted, silent failure at a severity that does not gate merge.

5. Scope each review round from the open-findings list, not the original plan. Before starting a new round, build its checklist from three sources:
   - every unresolved finding from prior rounds, including minors;
   - any re-validation steps triggered by merging or rebasing the base branch;
   - the planned work.
   A round should not begin with known open items absent from its scope.

6. Add a post-merge-from-base checklist item. Whenever the base branch is merged in, re-verify all merge-sensitive references and re-run invariant checks before requesting review.

Signal to watch for: any stored hash, id or snapshot that refers to another branch's state, combined with a test that compares against a constant. That pairing is a silent-staleness bug waiting to happen.
