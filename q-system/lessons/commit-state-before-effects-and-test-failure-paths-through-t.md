---
id: commit-state-before-effects-and-test-failure-paths-through-t
kind: methodology
title: Commit State Before Effects, and Test Failure Paths Through the Real Caller
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: a periodic job (a heartbeat, poller, or watchdog) reads saved state, decides what to do, performs side effects such as sending notifications, and then saves the new state. The failure mode it most needs to handle is often the same one that breaks its own persistence, for example a full disk, a read-only volume, or an unavailable store.

1. Commit before you act, through one chokepoint.
- If effects run before the save, a failed save leaves the record frozen. Every later run reads the same last good state, makes the same decision, and repeats the effect: duplicate alerts, repeated messages, repeated escalations.
- Adding guards to each acting branch one at a time does not converge. Any branch that acts on a frozen record will repeat, and reviewers will keep finding the next unguarded branch.
- Structure each run so that it computes the new state, attempts to persist it, and only then performs effects. Route every branch through one commit step.
- Define a single explicit policy for what a run may do when the commit fails. Examples are "suppress all effects", "emit one degraded-mode signal, rate-limited by an independent mechanism", or "fall back to an alternate store". Apply it to all branches at once instead of deciding branch by branch.
- Review check: list every code path that causes an external effect, and confirm that each one runs after the commit and obeys the commit-failure policy.

2. Specify state-transition rules per edge and test them from every starting state.
- Hysteresis and debounce rules (for example, enter critical after N consecutive bad readings, exit after M good readings) tend to change shape between fix rounds. Each new shape introduces new edge bugs.
- Write the rule as one sentence per transition edge: from state X, condition C moves the job to state Y. Each sentence must hold no matter which state was last reported.
- Write a table-driven test that starts from every reportable state (ok, warn, critical, and so on), not only from a fresh or empty file. Assert both the resulting state and the effects emitted.
- Watch for rules that track a direction or a worst-so-far value. These often escalate too fast, for example entering critical on a single critical reading, or behave differently depending on the intermediate state.

3. Exercise the failure path through the real caller.
- A unit under test may be invoked by an outer job that performs its own I/O first, such as writing a receipt, a log line, or a lock file. Under the same failure condition, that outer write can raise before the unit is ever reached.
- Calling the unit directly in tests hides this. The scenario the feature exists for is never run end to end.
- Name the implicit contract ("the caller reaches the check even when the disk is full") and enforce it with a test that simulates the failure at the top-level entry point.
- Make the caller's own pre-work tolerant of the failure, or reorder it so the check runs first.

General heuristic: when a component exists to handle condition F, assume F also breaks your own writes, logs, and callers. Design the persistence order and the tests around that assumption.
