---
id: stale-branches-surface-hidden-test-order-coupling
kind: pattern
title: Stale branches surface hidden test-order coupling
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a change that has been through several review rounds suddenly fails CI on a test it never touched, often right when review rounds have run out. Two independent causes tend to combine here.

1. Hidden order-dependence in the test suite. Tests can pass in every selection the mainline normally runs and still fail when two unrelated groups share one process. The typical cause is module or namespace collisions: two test groups use the same short module name, global registry key, or cached import. The second group then silently loads the first group's object. This defect is latent and pre-existing. Narrow selections never expose it, so it looks like the new change introduced it.

2. A stale base widens the apparent diff. When CI chooses tests based on files changed relative to the mainline, a branch that has not merged or rebased onto the current mainline is compared against the mainline's newer changes as well as its own. CI then selects tests for code the change never touched, and that broader selection is exactly what triggers the latent collision in cause 1.

How to diagnose:
- Check whether the failing test belongs to an area the change modified. If it does not, suspect selection widening before suspecting the change.
- Compare the CI-computed changed-file list with the author's intended diff. A mismatch means the base is stale.
- Reproduce locally by running the two test groups together in one process, then each alone. Pass-alone plus fail-together confirms order or collision coupling.
- Look for duplicate short module names, shared global state, import caches, or fixtures that leak across groups.

How to prevent:
- Sync the branch with the mainline before the final review rounds and before relying on a CI result. Treat a stale base as a review-readiness blocker.
- Make the suite order-safe. Give test modules unique names or use package-qualified imports, isolate global state, and run randomized or mixed-group selections periodically so latent coupling surfaces on the mainline rather than in someone's feature branch.
- Keep diff-based test selection honest by computing it against the merge base after syncing.
- In root-cause analysis, separate real causes from coincidental scope noise. Out-of-scope edits should still be reverted for scope discipline, but confirm whether they actually caused the failure before blaming them.

General principle: a red test outside your change usually exposes an implicit contract (test isolation, or the assumption that the diff is computed against a fresh base) rather than a regression. Fix the contract, not just the instance.
