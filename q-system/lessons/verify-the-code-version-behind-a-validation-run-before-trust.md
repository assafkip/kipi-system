---
id: verify-the-code-version-behind-a-validation-run-before-trust
kind: methodology
title: Verify the code version behind a validation run before trusting its results
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a long-running validation job (a dry run, a staging proof, a soak test, a benchmark) produces a report, check which code it actually ran before you interpret the outcome. Compare the commit or build identifier the job ran against with the current tip of the integration branch.

How to apply:
1. Make every validation job record the exact revision it executed, both at startup and in its final report. If the job can't report this, add that first.
2. Before reading results, compare the recorded revision with the current head of the mainline branch. Note how far behind it is and which changes it is missing.
3. If changes relevant to the behavior under test landed after the job started, treat the results as describing the old code. Restart the job on the current revision instead of reasoning around the gap.
4. For long jobs, check for upstream changes during the run too, not only at the end. Restart early when relevant changes merge mid-run, rather than waiting for a result you'll have to discard.
5. When reporting results, state the revision they apply to, so readers can judge staleness themselves.

Why: a passing or failing report from an outdated snapshot can falsely confirm a fix, or flag a bug that's already resolved. Either way, decisions get made about code that no longer exists.

When it matters: most on high-churn days with many merges, or when the job runs a long time relative to merge frequency. When the branch is quiet and nothing has landed since the job started, this check adds little and can be skipped.
