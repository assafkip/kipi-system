---
id: verify-a-diverged-branch-is-level-with-its-base-before-runni
kind: methodology
title: Verify a Diverged Branch Is Level with Its Base Before Running Sync Scripts
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Before running any automated sync, update, or migration script against a working branch that has diverged from its base branch, confirm the branch is level with the base: zero commits behind and zero commits ahead. A quick ahead/behind comparison against the up-to-date base (for example, fetching first and then counting commits in each direction between the two refs) is enough.

Why: sync and update scripts usually assume the code they operate on matches the current state of the base branch. When a branch has fallen far behind, the script may hit files, schemas, or interfaces that have since changed, producing failures that look like script bugs but are really drift. If the same sync keeps failing the same way, check branch divergence before debugging the script itself.

How to apply:
1. Fetch the latest base branch.
2. Count commits behind and ahead relative to the base.
3. If either count is nonzero, reconcile first (rebase, merge, or reset as appropriate), then re-check.
4. Only run the sync or update once both counts are zero.

When to skip: a branch that never diverges from its base (for example, one that only fast-forwards) gains nothing from this check. It matters once two branches have drifted apart.
