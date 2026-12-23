---
id: triage-a-backlog-before-estimating-from-its-size
kind: methodology
title: Triage a backlog before estimating from its size
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Raw ticket counts are a poor proxy for remaining work. Before you estimate effort or commit to a timeline based on how many items are in a backlog or priority list, run a quick triage pass and sort every item into one of four buckets: (1) already done, meaning it was resolved but never closed; (2) stale, meaning it is obsolete, superseded, duplicated, or no longer relevant; (3) real and actionable now; and (4) blocked, meaning it is waiting on input, a decision, or action from someone else. Estimate only from bucket 3. Track bucket 4 separately as a dependency list to chase, not as work you can schedule. Close or archive buckets 1 and 2 so the list stays honest for next time.

Why it works: backlogs build up silent completions and dead items over time, so the real workload is often a small fraction of the visible count. A list that looks large and urgent can shrink to a handful of real tasks once triaged. Estimating from the raw number inflates scope and misallocates effort.

How to apply: timebox the pass. For each item, take a quick look to verify its current state, assign a bucket, and move on without starting the work. Re-check the status of anything marked 'critical' instead of trusting its label.

Limits: triage has a fixed cost, often around half an hour for a medium-sized list. For short lists, that overhead can exceed the savings, so skip it and just work through the items. Use triage when the list is long, old, or inherited.
