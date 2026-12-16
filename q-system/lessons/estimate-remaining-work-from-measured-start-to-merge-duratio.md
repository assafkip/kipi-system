---
id: estimate-remaining-work-from-measured-start-to-merge-duratio
kind: methodology
title: Estimate remaining work from measured start-to-merge durations, not change size
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When forecasting how long in-flight work items will take to finish, base the estimate on observed elapsed time from when work actually began to when it was merged, rather than on proxies such as diff line counts, file counts, or compute/token cost.

How to apply:
1. Record two timestamps per work item: the moment active work genuinely starts (not when it was created or queued) and the moment it merges.
2. Collect these durations across recent comparable items to build an empirical distribution (e.g., range and median).
3. For an item already in progress, estimate remaining time as the typical start-to-merge duration minus time already elapsed, bounded by the observed range.
4. Treat size-based heuristics with suspicion: large diffs often complete quickly when the work is mechanical or well-scoped, so line counts and cost can overstate duration by an order of magnitude.
5. Periodically refresh the sample so the estimate tracks current tooling and workflow speed.

Limits: this method only applies to items that have actually started. It says nothing about queue wait time before work begins; forecast that separately (e.g., from throughput and queue depth) and add it on for items not yet started.
