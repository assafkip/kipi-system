---
id: make-cleanup-jobs-pressure-aware-and-judge-reclaimability-by
kind: pattern
title: Make cleanup jobs pressure-aware and judge reclaimability by actual state
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a background job reclaims disk-heavy artifacts (working copies, build trees, caches, temp checkouts), two design mistakes commonly let finished artifacts pile up until storage nearly runs out.

1. Fixed timing that ignores resource pressure. Grace periods, retention windows and sweep intervals are often hard-coded when capacity is plentiful and never compared with current free space. The cleaner then runs at the same relaxed pace whether the disk is 10% or 95% full.
- Read current free space (and, if useful, its growth rate) on every run.
- Define tiers, for example normal, elevated and critical, each with its own retention and sweep interval. Shorten the waits and run more often as free space drops.
- At the critical tier, reclaim anything provably safe right away, not only items past their normal age.
- Emit a metric or alert when a pressure tier changes, so humans see the trend before the job runs out of room.
- Test the job against a simulated near-full disk, not only the comfortable case.

2. Using a proxy signal as a blanket keep. An external status such as an open review, an open ticket or a flag of 'associated with something active' gets treated as proof that work is still in progress. The real question is whether deleting the artifact would lose anything or disrupt anyone. Proxy states often outlive the work: a change sits open in review long after the local copy is fully committed, pushed and abandoned.
- Write an explicit reclaimability predicate from direct, checkable facts. Examples: no uncommitted or untracked changes; everything pushed to a durable remote; no recent modification or access; no running process, lock, session or assigned worker using it.
- Let proxy signals adjust the policy (a longer grace period, say) rather than veto removal outright.
- Keep reclamation reversible where you can, for example by recreating from the remote, so removing a clean, pushed artifact costs little.
- Add tests that state the implicit contract outright. One should show that an artifact with an open proxy state but otherwise clean, pushed and idle IS removed. Another should show that a dirty or in-use artifact is NOT removed, whatever its proxy state.

General principle: cleanup logic should respond to the resource it protects and decide from ground-truth state, not from convenient stand-ins. Review every 'always keep if X' rule by asking whether X truly means data loss or interruption would follow, and whether a test confirms that answer.
