---
id: dedupe-concurrent-work-on-in-flight-state-not-only-on-comple
kind: pattern
title: Dedupe concurrent work on in-flight state, not only on completed results
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Failure mode: a guard that skips duplicate work by checking for a finished result (e.g., 'a verdict already exists for this exact input version, reuse it') does not protect against concurrent duplicates. If two runs for the same input start before either finishes, both see 'no result yet', both proceed, and both do the full work. When a budget or cap counts completed artifacts rather than distinct inputs, each duplicate run consumes a unit of that budget, so the cap can be exhausted early and leave the newest input unprocessed.

How to prevent it:
1. Key the dedupe on the work identity (e.g., item ID + exact version/hash), and claim that key at the START of a run, not only on completion. Use an atomic claim: a lock file created with exclusive-create semantics, a compare-and-set row, or a lease with an owner and expiry so a crashed run doesn't block forever.
2. On start, check three states: completed result for this key (reuse it), active claim for this key (skip, wait, or attach to it), or nothing (claim and run).
3. Make budgets and caps count distinct work keys, not output files or run attempts. Duplicate or retried runs for the same key should not spend extra budget.
4. Release or finalize the claim when the run ends; make stale claims recoverable via lease expiry and verify the owner before overwriting.
5. Reserve budget for the latest version: when a cap is near, prefer processing the newest input over re-processing an already-covered one, so the final state is never left unprocessed.

Test it: launch two runs for the same key simultaneously and assert exactly one does the work, the other reuses or skips, and the cap counter increments once.
