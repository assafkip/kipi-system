---
id: enumerate-every-value-on-every-axis-of-a-decision-truth-tabl
kind: methodology
title: Enumerate every value on every axis of a decision truth table, including failure states on past slots
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you specify or test a monitor (a watchdog that alerts when a scheduled job is overdue) with a truth table, the table only protects you on the cells it actually lists. A common gap is listing just the happy and empty values of an input. For example, the job's result is listed only as 'succeeded' or 'no record', and only for the most recent scheduled slot. Real inputs also include 'failed', 'rejected', and records attached to earlier slots. Those cells are missing values, and bugs live there unobserved.

Typical failure this produces: the monitor treats any result record as progress. A failed run then quietly settles the slot it belongs to. The owed slot moves forward each period and its grace window restarts every time. A job that fails every period never alerts, so a failure record makes the monitor quieter than no record at all.

How to apply:
1. For each axis of the decision (schedule type, whether it fired, what result was recorded, which slot the record belongs to), write out the full set of values. Include failure, refusal, and absence, not only success.
2. Cross the axes and make every combination a row before writing or changing logic. Include records on the current slot and on earlier slots, for each schedule cadence (for example hourly and daily).
3. Make the semantics explicit. Only a successful outcome settles an obligation. A non-success record settles nothing, and the earliest unsettled obligation stays owed with its original deadline.
4. Add rows that pin user-visible output, not just the alert/no-alert bit. Pick a case where the deadline text could plausibly come from the wrong slot, such as a long outage. Assert that the message shows that slot's own deadline and the time the outage began, not a value derived from a nearby event.
5. Make the check able to fail. Run the new rows against the code before the fix and confirm they go red. Record the count of red rows in the change description. Then apply the fix and confirm the whole table goes green.
6. When a review finds a bug, ask which axis value was missing from the table. Add the whole missing slice of rows, not just the single reported case.
