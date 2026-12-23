---
id: verify-branch-divergence-is-zero-before-running-sync-scripts
kind: methodology
title: Verify branch divergence is zero before running sync scripts
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Before running any sync, update, or migration script against a working checkout that may have drifted from the mainline branch, confirm it is level with mainline: zero commits behind and zero commits ahead. Fetch the latest remote state first, then compare the two branches (for example, count commits in each direction between the checkout's branch and the mainline). If either count is non-zero, reconcile first by rebasing, merging, or resetting as appropriate, and only then run the script.

Why: sync and update tooling usually assumes a recent baseline. Run against a checkout that is far behind, it can fail in confusing ways, apply stale changes, or produce conflicts that look like bugs in the tool rather than in the starting state. Repeated failures with the same symptom are a strong hint that the baseline, not the script, is the problem. Check divergence before debugging the tool itself.

When to apply: any checkout or branch that is long-lived or worked on independently of mainline and can drift. Make the divergence check a gating pre-step, ideally automated inside the script so it refuses to run, or warns loudly, when the counts are non-zero.

When to skip: checkouts that always track mainline directly and never accumulate independent commits. In that case divergence can't occur and the check adds nothing.
