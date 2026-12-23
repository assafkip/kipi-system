---
id: guard-against-concurrent-duplicate-runs-not-just-completed-o
kind: pattern
title: Guard against concurrent duplicate runs, not just completed ones
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated process (such as a reviewer, checker, or job runner) is rate-limited or capped per target, a deduplication guard that only checks for a finished result is not enough. If the guard asks only 'is there already a completed result for this exact input?', two runs that start close together will both see nothing, both proceed, and both consume budget. The duplication is invisible until the cap is hit and real work, such as the newest change, goes unprocessed.

How to apply:
1. Treat 'in progress' as a first-class state. Before starting work, atomically claim the target and its exact version (for example, item ID plus content hash or revision) by writing a lock, lease, or pending marker. A second run that finds a live claim should wait for that result or exit, not start its own.
2. Make the claim atomic. Use a create-if-absent operation, compare-and-swap, a database unique constraint, or an exclusive file create. A check followed by a separate write leaves a race window.
3. Give claims an expiry or heartbeat so that a crashed run does not block the target forever. A stale claim should be reclaimable.
4. Count the cap in the unit you actually mean to limit. If the budget is meant to cover distinct inputs or versions, deduplicate by that key when counting. Do not count raw artifacts or invocations, because duplicates of the same version will then use up rounds.
5. Reserve headroom or put the latest input first. When a cap exists, make sure the most recent version can always be processed, for example by replacing obsolete pending runs instead of adding to them.
6. Test the race on purpose. Start two runs for the same input at the same moment and check that exactly one does the work and only one unit of budget is spent.

Root-cause lesson: idempotency guards keyed on completed output protect against re-runs that happen one after another, not ones that overlap. Any capped or costly operation that can be triggered more than once at a time needs mutual exclusion at start time, plus cap accounting keyed to logical identity.
