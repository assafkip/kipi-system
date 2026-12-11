---
id: resource-reclaims-that-stay-fixed-recurring-producers-merge-
kind: methodology
title: Resource Reclaims That Stay Fixed: Recurring Producers, Merge-Gated Completion, and Re-Measured Plans
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a capacity problem such as low disk space, quota exhaustion or queue backlog is marked resolved and then comes back within days, the cause is usually in the process around the fix, not in the cleanup itself. Use these checks to make a reclaim hold.

1. A one-time cleanup of a class that refills is not a fix.
- For each category you reclaimed, ask whether it regrows on its own. Typical examples are temporary checkouts, build caches, logs and artifacts.
- If it regrows, the fix must include a scheduled producer that repeats the reclaim. A cron job, a launch agent or a post-task hook all work.
- The producer should write a durable record of each run. Then you can check that it is still running and see how much it reclaims each time.
- Measure the refill rate soon after the cleanup, for example over two to four days. If the class refills faster than you plan to run the reclaim again, the follow-up task to automate it is the real fix and cannot sit in a backlog.
- An ad-hoc script that no scheduler or config references does not count as a fix, however much it freed.

2. Tie "Done" to code actually landing.
- A tracker's Done state is an implicit contract that the change exists in the system. Enforce it.
- Add a gate that refuses or flags Done when the linked change request is missing, unmerged or closed without merging.
- Add a consumer for the reverse event. When a change request linked to a Done ticket is closed unmerged, something must reopen the ticket or alert its owner.
- Ask of every terminal state, "who reads this, and what do they do?" If the answer is no one, the signal is lost.
- Treat a ticket description that says the work is uncommitted or pending as blocking closure.

3. Re-measure the plan when a decision removes its main source of savings.
- A capacity plan is a sum of expected gains measured against a goal, such as staying well above a floor.
- If a stakeholder's legitimate ruling takes out one line item, recompute the total against the goal.
- Do not just mark the item superseded and carry on.
- If the remaining items no longer reach the goal, find new sources or reopen the goal.
- Check that every item which was supposed to become an artifact actually did. A script, a job or a policy left as prose has not been implemented.

4. Use instruments that are reliable at the scale you care about.
- Free-space and usage readings can swing by gigabytes within seconds. Background processes such as snapshots, purgeable storage, caches, swap and indexers all cause this.
- Near a threshold, one reading cannot decide pass or fail.
- Take several samples over a window and report the minimum or a low percentile, along with the spread.
- Prefer per-category accounting, such as directory sizes or the reclaim tool's own logged byte counts, to show cause and effect.
- Leave margin above the floor larger than the instrument's noise.

Verification before closing any reclaim:
- Rerun the measurement after a refill interval, not just right after the cleanup.
- Confirm the recurring producer has run at least once on its own.
- Confirm the code is merged and deployed.
- Confirm the remaining plan still sums to the goal.
