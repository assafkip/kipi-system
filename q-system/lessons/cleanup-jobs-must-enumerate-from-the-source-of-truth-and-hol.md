---
id: cleanup-jobs-must-enumerate-from-the-source-of-truth-and-hol
kind: methodology
title: Cleanup Jobs Must Enumerate From the Source of Truth and Hold Up Under Pressure
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When something keeps leaking disk space even though a cleanup job exists, look at how the cleanup finds its targets and at every other thing that uses the same disk. Cleaning harder is rarely the fix.

1. Ask the system that creates the resources, not a list of path patterns. A cleanup that walks hand-kept folder patterns quietly misses anything made somewhere else. Each new location turns into another pattern patch, and the gap comes back. Ask the owning tool to list what it has created (for example, the version-control tool's own registry of checkouts, repeated for every repository) and use that list. To check coverage, compare a dry run of the deployed job with a full listing from the source of truth. If the job sees a small fraction of the resources, or would remove almost none, the way it finds targets is broken. Also look for leftover pattern rules that pin whole categories forever, such as copies kept for retired jobs.

2. Measure who creates the most, and check that it has a remover that works while it is still running. Rank space use by creator before choosing a fix. Often one long-lived session or workspace holds more than the whole stale-resource cleanup would free. If the only cleanup runs when the owner ends, nothing reclaims space during long sessions. Add a remover that works while the owner is running, triggered by an explicit release marker.

3. Audit the safety rules that block removal of released items. Rules like a cap on a preserve or snapshot store, a per-item size cap, a 'modified after release' check, or 'contains a secret-looking file name' can each keep released items around without end. For each rule, write down who set it and why, and measure in a dry run what it holds back. If a rule keeps gigabytes in place to avoid saving a few hundred megabytes, rethink it. Add tests that prove released items really get removed under realistic conditions.

4. Account for consumers that share the disk but are not files you clean. Swap or virtual-memory files grow on the same volume when memory use spikes, and no file cleanup can get that space back. Sample swap use over time and profile memory-heavy steps, such as reading a whole large log into memory. Fix those steps with streaming or bounded reads.

5. Make sure the cleanup can still run at the low-space threshold. Check what the cleanup does when free space is already below the stop limit. Rules that refuse to act, or that need scratch space themselves, can deadlock it at the very moment it is needed. Keep an emergency path that removes items while using very little disk and is not blocked by the normal guards.

Tag each root cause by type (implicit contract, missing test, capacity) so the fix goes to the right place: change how targets are found, add tests, or change capacity or memory use.
