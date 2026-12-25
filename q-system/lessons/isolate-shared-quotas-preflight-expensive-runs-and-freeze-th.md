---
id: isolate-shared-quotas-preflight-expensive-runs-and-freeze-th
kind: methodology
title: Isolate shared quotas, preflight expensive runs, and freeze the done-line
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a validation or dry-run of a system is slow and expensive, three failure patterns tend to stack up and turn a handful of fixes into many rounds of rework. Each has a simple countermeasure.

1. Isolate every shared resource, not just the obvious one.
A dry-run harness usually redirects the most visible state, such as data stores or output directories, away from production. It often misses shared budgets: rate limiters, daily quotas, cost caps and usage ledgers. If the test run draws from the same quota window as the live system, two things go wrong. The test can exhaust the quota and starve itself, which looks like a product bug. It also spends production's budget, so live traffic gets refused. Lifting or resetting the cap in the middle of a window can make this worse.
How:
- List every piece of mutable or metered state the system touches, including quota ledgers, rate-limit counters, caches, and locks.
- Make the harness redirect all of it, or explicitly assert that each one is isolated.
- Treat any state left unisolated as an implicit contract and document it.
- Watch per-window usage. A spike that reaches the cap on test days is the signature of this fault.

2. Run a cheap preflight before every expensive run.
If a run takes close to an hour, it should never be the first thing that finds a fault a static check could catch in seconds. Each such fault costs one full run.
How: build a preflight script that must pass before the long run starts. Typical checks:
- The code under test is the intended fresh revision, not a stale checkout or cached build.
- Every enabled component or channel has its required adapters, credentials and test fixtures configured.
- Remaining quota or budget covers the projected spend, for example units × items × retry attempts, with headroom.
- Required environment variables point to isolated locations.
When a long run fails for a reason a preflight could have caught, add that check to the preflight. Do this before you rerun.

3. Freeze the acceptance criterion and sequence new requirements behind it.
A gate such as "the system works end-to-end on all targets" can quietly absorb every new quality rule decided along the way. Each addition puts another change in front of the next run. Each run is another chance to hit a new environment fault. The gate keeps moving.
How:
- Write the done-line down and keep functional proof separate from quality improvements.
- Record new rulings promptly. Schedule them as follow-up gates rather than folding them into the current one, unless they block correctness.
- Re-evaluate scope only between runs, and only on purpose.

Diagnostic heuristic: if fix count and run count grow faster than the original failure list, ask three questions. Is the harness leaking shared state? Are long runs being used as the detector for static faults? Is the target moving?
