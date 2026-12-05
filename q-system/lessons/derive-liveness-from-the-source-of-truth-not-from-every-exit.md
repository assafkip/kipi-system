---
id: derive-liveness-from-the-source-of-truth-not-from-every-exit
kind: pattern
title: Derive Liveness From the Source of Truth, Not From Every Exit Path
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a piece of state (a pending request, flag, or obligation) is recorded in one place, but whether it is still valid depends on another piece of state stored elsewhere. The validity is kept in sync by hooking every code path that removes, releases, or replaces the underlying record. This is an implicit contract: every such path is a 'door' through which the dependent state can become stale, and every newly added path is a new door that nobody remembers to guard.

Symptom: repeated review rounds each find one more scenario where the dependent state outlives its reason to exist. Each fix patches the specific path the reviewer named. The bug keeps coming back because the fixes answer 'where does the record go away?' instead of 'is the thing this state depends on still true?'.

How to fix it:
1. Name the invariant directly. For example: 'this pending item is live if and only if its backing record exists and is open.'
2. Compute liveness from the authoritative source at read time, or reconcile it in one central place. Do not push updates from each mutation site.
3. If push-style cleanup is unavoidable, route all removal and replacement operations through a single choke point that enforces the invariant. Make bypassing it hard, for example through encapsulation or a single mutation API.
4. Write one property-style or lifecycle test that asserts the invariant after an arbitrary sequence of operations, including future ones. Avoid one test per reviewer-named scenario.

Review heuristic: when a second fix lands for the same 'X outlived Y' class of bug, stop patching paths. Enumerate every operation that can mutate the source record. Ask whether liveness can be derived instead of maintained. A recurring 'each round pinned only the scenario the reviewer named' pattern is a signal of an unguarded implicit contract, not of individual bugs.
