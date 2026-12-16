---
id: check-resource-headroom-before-blaming-process-for-slow-para
kind: methodology
title: Check Resource Headroom Before Blaming Process for Slow Parallel Work
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When parallel work items move slower than expected, verify physical resource limits before attributing the slowdown to process overhead such as review cycles, approvals, or coordination.

How to apply:
1. Identify what each concurrent work item consumes while in flight: disk space for checkouts, builds, artifacts, or commits; memory; CPU; network; or locks on shared resources.
2. Measure available headroom for each resource and divide by the per-item footprint. The result is your true maximum concurrency, regardless of how many items are nominally scheduled.
3. Compare that ceiling against observed concurrency. If the effective parallelism matches the resource ceiling (for example, only one item can progress at a time because free space covers only one), the resource is the bottleneck.
4. Only after ruling out resource caps, investigate process factors like review rounds or handoffs.
5. If a process fix has already been applied and throughput did not improve, treat that as a strong signal that the real constraint lies elsewhere, and check infrastructure first.
6. Remediate the actual cap: free or expand space, clean stale artifacts, or reduce per-item footprint. Add a pre-flight headroom check or monitoring alert so the constraint is visible before work stalls.

Key principle: a silent resource limit can serialize work that appears parallel, and it is easily mistaken for process friction. Measure capacity before optimizing workflow.
