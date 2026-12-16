---
id: stale-branches-and-order-unsafe-test-suites-produce-misleadi
kind: methodology
title: Stale branches and order-unsafe test suites produce misleading CI failures
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a pull request fails CI on a test it never touched, check two interacting causes before changing the PR's own code.

1. Test isolation that depends on order or co-location. Some suites pass when run alone or in narrow selections but fail when mixed into one process with other suites. Common causes are module or package name collisions (two test directories each defining a helper module with the same name), shared global state, import caching, and leftover fixtures. These defects are latent. The main branch's usual, narrower test selections never trigger them, so they look like new breakage when a different selection finally combines the suites.

How to handle it:
- Reproduce by running the failing test in the same combined selection CI used, then on its own. If it passes alone and fails when combined, it is an isolation bug, not a regression from your change.
- Fix the root cause separately from the feature work. Give modules unique names or use proper package namespaces, isolate test roots, reset global state in fixtures, or run conflicting suites in separate processes.
- Add a CI check that periodically runs the full suite in one process, or in randomized order, so these collisions surface on their own and not during an unrelated PR.

2. A stale base inflates the apparent diff. If a branch has not merged or rebased onto the current main before its final review and CI rounds, diff-based test selection and reviewers may compare it against a moving target. Changes that landed on main can then appear as part of the PR. CI selects and runs tests the PR never affected, and reviewers spend rounds on code that is not the author's.

How to handle it:
- Sync the branch with the latest main before the last review round and before the final CI run, not only at the start.
- When CI fails on unexpected tests, first compare the PR's true diff (against the merge base after syncing) with the set of tests CI selected. A mismatch points to a stale base.
- If the process caps review rounds, treat the base sync as a mandatory step before entering the final round, so a round is not spent on phantom diffs.

3. Triage discipline:
- Separate actual causes from coincidental noise. Out-of-scope edits made in the same PR should be reverted for scope hygiene, but do not assume they caused the failure without evidence.
- Classify the failure as a pre-existing latent defect exposed by a wider selection, not a regression, and track it as its own work item.
- Write down the implicit contract that was broken (here, that suites are safe to co-locate in one process and that a PR is evaluated against an up-to-date base), and make it explicit through tooling or checklist steps.
