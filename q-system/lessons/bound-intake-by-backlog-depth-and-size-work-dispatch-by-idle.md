---
id: bound-intake-by-backlog-depth-and-size-work-dispatch-by-idle
kind: pattern
title: Bound intake by backlog depth and size work dispatch by idle capacity, not timers
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: a work queue that is fed by automated producers and drained by a pool of workers can grow without limit while every individual guardrail reports healthy. Two failure modes usually combine.

1. Intake limits that never look at the queue. Per-producer daily caps and format checks each look reasonable on their own, but they never add up to a total bound. Add exemptions for 'real' work and a policy like 'every finding must become a ticket', and nothing in the system defines what should happen when the backlog already exceeds what the workers can finish.

How to fix:
- Give every producer one shared signal: current open depth compared with measured throughput (items closed per day). Producers check it before filing.
- Define an explicit overflow behavior for when depth exceeds N days of throughput. Options include deduplicating against open items, merging into an existing parent item, lowering priority into a parking lane, or refusing and logging. Make 'file everything' and 'the backlog is full' two halves of a single contract.
- Dedupe at the intake boundary that every path shares, including manual and connector-driven paths, not inside individual producers.
- Treat a merged guardrail with a placeholder config as not shipped. Verify it has real inputs and that it measures the aggregate, not one source's noise.

2. Dispatch rate set by the scheduler's timer instead of by free workers. A dispatcher that runs periodically can leave most workers idle even though the capacity reporting is correct. Measure one full day before changing anything:
- Actual ticks per hour versus intended. Fixed-delay-after-exit schedulers drift, and the wait can dominate wall time.
- Passes wasted polling sources with nothing ready. Skip sources with zero eligible items cheaply, or switch to event-driven wakeups.
- Resource gates whose per-job reservations were sized for an older, heavier workload. Re-measure the real footprint and gate on observed free resources.
- Scheduling refusals caused by missing metadata, such as items that do not declare what they touch and so cannot run in parallel. Require that metadata at intake, or infer it.
- Ticks aborted by benign concurrent state changes. Re-read and continue instead of discarding the whole pass.

How to fix: make the dispatcher loop while there are free workers and eligible items, and stop only when one of them runs out. Wake it on events such as an item becoming ready or a worker finishing, with the timer kept only as a fallback.

General check: put a single alert on the ratio of inflow to outflow, or on backlog age. Per-component health checks will not catch a system-level imbalance.
