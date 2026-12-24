---
id: bound-total-backlog-depth-and-size-dispatch-by-capacity-not-
kind: methodology
title: Bound Total Backlog Depth and Size Dispatch by Capacity, Not Tick Rate
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When automated producers create work items faster than a worker pool can close them, the backlog grows without limit, and per-source rate caps do not catch it. Two separate failures usually combine to cause this. Producers never look at total queue depth. Consumers start work at a rate fixed by their scheduling loop rather than by how much capacity is free.

**1. Give every producer a depth-aware counterpart.**
- Per-day counters and shape or validity checks on each intake path cap one source. They do not cap the total. Exemptions for 'real' work can be correct on their own, but they leave the sum unbounded.
- Any rule like 'record a work item for every finding' needs a paired rule for what happens when the queue is already deeper than the pool can drain. Options include merging into an existing item, attaching the finding as evidence, deferring to a holding area, or raising the bar for new items.
- Put this check at the shared filing layer that every producer goes through, including ad-hoc and interactive paths. Add deduplication at the same layer.
- Compare the inflow rate (items created per day, across all sources) with the closure rate (items finished per day). Alert when inflow persistently exceeds closure, or when depth divided by closure rate goes above a set number of days.
- Check that any 'noise floor' or precision gate you ship is actually wired to live data and measures total depth. A merged gate with a placeholder config, or one that tracks a single source's noise, gives false assurance.

**2. Measure the dispatcher's real throughput before assuming it is capacity-bound.**
Instrument each dispatch cycle over a full day. Record cycles per hour, starts per hour, free worker slots at each cycle, and why each cycle ended. Common hidden limiters:
- **Scheduler semantics.** An 'interval' that counts from when the previous run *ended* lowers the real frequency and can leave most of the day idle. Use a fixed-rate schedule, or trigger on events such as an item becoming ready, a slot freeing up, or a merge.
- **Wasted passes.** Polling sources that have nothing ready uses up the per-cycle budget. Skip empty sources cheaply, or poll only sources with ready items.
- **Stale resource reservations.** Safety gates sized for an older workload profile, such as a fixed memory reservation per run, can block starts while real headroom is plentiful. Re-measure actual per-run cost whenever the execution backend changes, and gate on observed free resources where you can.
- **Refusals that consume budget.** If a cycle has N attempts and conflict checks reject items (for example, items that do not declare what they touch, so parallel safety cannot be shown), the cycle can end without starting anything. Do not count refusals against the start budget. Require producers to declare the metadata that parallel scheduling needs.
- **Over-eager staleness aborts.** Aborting the whole cycle whenever external state changes mid-cycle wastes it. Revalidate only the affected item instead.

**3. Close the loop between reporting and acting.**
A component that correctly reports free capacity does nothing unless something reads that report and raises the dispatch rate. Check that every capacity signal has a consumer that changes behavior.

**Diagnostic habit.** For each existing fix, ask whether it is merged, whether it is actually wired to live inputs, and whether it measures the quantity that matters. A fix that is merged but disconnected, or that measures the wrong thing, is a common reason a known problem keeps happening.
