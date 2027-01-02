---
id: check-resource-headroom-before-blaming-process-for-slow-para
kind: methodology
title: Check resource headroom before blaming process for slow parallel throughput
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When parallel work runs slower than expected, measure the physical resources each concurrent unit needs before changing the process. Teams often assume coordination overhead is the bottleneck, such as review cycles, approvals, or handoffs. The real limit can be a plain capacity constraint that quietly serializes the work.

How to apply:
1. Before tuning process steps, list the resources each parallel job uses: disk space for checkouts, builds, and artifacts; memory; CPU; network; and locks or slots on shared services.
2. Measure free capacity against the per-job footprint. Work out how many jobs can actually run at once, e.g. free disk divided by the space one job's working copy and build outputs take.
3. Compare that number to the parallelism you expect. If it is lower, the resource is the real cap and process changes will not help.
4. If you already fixed a process bottleneck and throughput did not improve, treat that as strong evidence the constraint is somewhere else. Check resources next.
5. Fix the constraint directly. Free or add capacity, clean up stale working copies and build caches, share read-only data between jobs, or reduce what each job uses.
6. Add a cheap preflight check that reports available headroom before launching parallel work. That way the limit is visible instead of showing up as unexplained slowness.

Principle: a capacity limit that only allows one job at a time looks just like a slow process. Verify the physical ceiling on concurrency before optimizing workflow.
