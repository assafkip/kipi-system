---
id: measure-authorship-against-one-upstream-baseline-not-a-movin
kind: pattern
title: Measure authorship against one upstream baseline, not a moving snapshot
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a check is meant to enforce "only the changes made by this unit of work" (for example, a scope or ownership check that runs at verification time), be careful about using "what differs from a snapshot" as a stand-in for that property. A snapshot diff counts every writer that touched the tree, not only the one you care about. Merges from the main line, automated hooks such as version bumps, regenerated or reloaded state, and similar side effects all show up in the diff and look like authored changes.

Symptom: review keeps turning up new false positives, each from a different writer. You fix them one at a time by adding exclusions, special cases, or per-writer filters. Each fix is local and plausible, and the list keeps growing. Read that growth as a design signal. When N separate patches all chase the same kind of discrepancy, a single source of truth is missing.

How to fix it:
1. State the real property in one sentence ("changes introduced by this unit of work") and the measured property in another ("changes since snapshot X"). Name every writer that can make them differ.
2. Don't filter writers individually. Define one authority for the baseline, usually the upstream side of the diff: the merge-base or integration point the work branched from, refreshed whenever upstream is merged in.
3. Compute that baseline once, in one place, the same way for every branch shape (linear, merged-from-main, rebased, hook-modified). Every consumer of the check uses this single computation.
4. Diff the work against that baseline. Upstream and integration changes then drop out by construction instead of by exception.
5. Treat anything left that isn't authored, such as files touched by automated hooks, as an explicit, declared category handled in the baseline definition. Don't scatter ad hoc skips across the check.
6. Add regression cases for each branch shape and each non-author writer. The test suite then documents the contract the check relies on.

Process lesson: if review rounds keep finding new instances of one failure class, stop patching after the second instance. Reframe the problem by asking what single authority would make the whole class impossible.
