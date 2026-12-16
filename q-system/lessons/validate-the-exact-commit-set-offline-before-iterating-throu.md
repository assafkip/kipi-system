---
id: validate-the-exact-commit-set-offline-before-iterating-throu
kind: methodology
title: Validate the exact commit set offline before iterating through slow commit gates
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: you need to commit a coherent subset of changes from a working tree that has accumulated a large amount of unrelated, uncommitted state, and the commit is guarded by slow checks (pre-commit hooks, CI-like validation). Each attempt takes minutes and reports only the first failing layer, so you discover missing or inconsistent files one round at a time and can exhaust any retry budget.

Why it happens:
1. Implicit contract: when a cross-cutting change has been applied across a dirty working tree, the set of files that must ship together is defined by actual dependencies, not by memory or a hand-written list. Any manually enumerated set is likely incomplete, so each round surfaces the next missing piece.
2. Process: using the real commit as the test harness means slow feedback loops and serial discovery of failures.

How to avoid it:
- Before the first commit attempt, derive the set mechanically. Scan the working tree for every file touched by or depending on the change (search for the changed identifiers, schemas, config keys, references), and diff staged vs. unstaged vs. upstream to see what the commit will and will not include.
- Materialize exactly what would be committed into a clean, temporary directory (e.g., export the staged index rather than testing the dirty working tree), then run the same validations there. This reproduces what the gate will see, with no contamination from uncommitted files, and typically runs in seconds instead of minutes.
- Make the offline run report all failures, not just the first, so you can fix the whole set in one pass.
- Only attempt the real commit once the exported snapshot passes cleanly; treat the gated commit as confirmation, not exploration.
- Separately, reduce the risk at the source: keep long-lived uncommitted state small, and reconcile a branch that has diverged far from its upstream before layering cross-cutting changes on top of it.

Rule of thumb: if a check is slow and shows one failure at a time, build a fast, faithful replica of its input and iterate there first.
