---
id: estimate-remaining-work-from-observed-start-to-merge-duratio
kind: methodology
title: Estimate remaining work from observed start-to-merge durations, not change size
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When forecasting how long in-progress work items will take to finish, base the estimate on measured elapsed time from the moment work actually begins to the moment it is merged, rather than on proxies like diff line counts, file counts, or spend/cost metrics.

How to apply:
1. Record two timestamps per work item: when active work genuinely starts (first commit, branch creation, or status change to in-progress) and when the change is merged.
2. Compute the start-to-merge span for a handful of recently completed items of similar type to build an empirical baseline (median and range).
3. For items currently in progress, estimate remaining time as the baseline span minus time already elapsed since start, rather than scaling from how large the resulting change is expected to be.
4. Treat size-based estimates with suspicion: large diffs can land quickly (generated code, mechanical edits, automated or assisted work), so line counts and cost figures routinely overstate duration by an order of magnitude.
5. Re-sample the baseline periodically, since tooling and workflow changes shift typical spans.

Limits:
- This only forecasts work that has already started. It says nothing about queue or wait time for items not yet picked up; estimate that separately from throughput and backlog position.
- Small samples give a rough range, not a guarantee; widen the estimate for items that differ in kind from the baseline set.
