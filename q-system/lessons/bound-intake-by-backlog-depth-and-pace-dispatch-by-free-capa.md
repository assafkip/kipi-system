---
id: bound-intake-by-backlog-depth-and-pace-dispatch-by-free-capa
kind: methodology
title: Bound intake by backlog depth and pace dispatch by free capacity, not by timers
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: an automated work queue grows faster than the workers drain it, and nothing alerts on it.

This happens when intake and dispatch are each tuned locally and no one owns the balance between them.

1. Gate intake on total depth, not only on per-source rate.
- Per-day counters and shape checks on each producer do not bound the total. Several producers each under their own cap can still add up to more than drain capacity.
- Exemptions for 'real work' are reasonable, but they make the total unbounded unless something else watches it.
- Any rule like 'file an item for every finding' needs a partner rule: what happens when the backlog already exceeds what the workers can finish in a set horizon. Options: merge into existing items, downgrade to a digest, require triage, or refuse new low-priority items.
- Dedupe at the point of entry, including manual and connector-based filing, not just in automated producers.
- Compare measured drain throughput with measured arrival rate. Alert when arrivals stay above drains.

2. When a fix is merged, check that it actually runs.
- A control whose config is a placeholder, or that measures a narrower signal than the problem (one source's noise instead of total depth), only looks like a fix.
- Before closing the issue, confirm the control is live, has real inputs, and acts on the metric that failed.

3. Make dispatch rate follow free capacity, not the scheduler's tick.
- Measure real ticks per hour against the configured rate. 'Wait N seconds after the previous run exits' is not 'run every N seconds'. Long runs plus a fixed post-exit delay can leave workers idle most of the day.
- Prefer event-driven or capacity-driven triggers, such as a slot freeing or an item becoming ready, over fixed sleeps.
- Spend the per-tick work budget only where it can succeed. Skip sources with nothing ready, using a cheap readiness index, before using a pass on them.
- Recalibrate resource reservations when the workload changes, for example when processes move to a lighter runtime. Use measured per-job footprint, and check the gate against observed headroom. If headroom was always well above the floor when the gate refused, the reservation is too large.
- Let refusals of one candidate fall through to the next instead of using up the tick's budget. Require work items to declare the metadata the scheduler needs to parallelize them, such as files or resources touched. Treat missing metadata as an intake defect, not a reason to serialize.
- Don't abort a whole tick on benign concurrent changes. Revalidate only the affected candidate.

4. Connect the signals.
- A capacity reporter that correctly shows free slots does nothing unless the dispatcher reads it and raises its rate.
- Wire 'free capacity' and 'backlog depth' into the decisions that control intake and dispatch, and alert when slots sit free while ready work waits.

Method: log every dispatch attempt with its outcome reason, then add up idle time by cause over 24 hours. Fix the largest causes first.
