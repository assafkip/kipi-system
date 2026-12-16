---
id: side-effects-at-chokepoints-check-every-caller-contract-and-
kind: methodology
title: Side Effects at Chokepoints: Check Every Caller Contract and Gate Live Writes Positively
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you add an external side effect (a write to a third-party API, a send, a publish) at a shared chokepoint, three failure modes tend to show up together. Each one has its own fix.

1. A chokepoint has more than one contract with its caller. Error behavior is only one of them.
- Before you design the hook, write down everything the caller does after the chokepoint returns, on both the normal path and the exception path.
- Treat latency as a contract. Suppose the caller runs time-sensitive work after a normal return, such as a confirmation, a lock release, or a deadline-bound acknowledgement. A side effect that "never raises" but adds seconds or minutes of work, like spawning a subprocess or calling an LLM or a network service, can still break that caller.
- Check every contract: the exceptions it raises, the time it takes, its ordering, and its return value. Prefer moving slow side effects off the critical path with async, a queue, or deferral, or bound them with a strict timeout.

2. Gate live writes with a positive production check. Do not rely on a list of non-production cases.
- A guard like "skip if running under the test runner" treats everything else as production. That includes review checkouts, worktrees, temp copies used for verification, and dry-run modes whose fake clients report success.
- Flip the condition. Perform the real write only when an explicit property holds, such as an opt-in flag, a production environment marker, or a verified canonical deployment location. Make that property part of the call contract itself, not just an ambient check.
- Dry-run fakes should not report a write as accepted unless the downstream code is also told it is a dry run. Otherwise later steps may act on a write that never happened.
- Assume sandboxes are leaky. If the code spawns its own child processes or agents, those children may reload credentials, connectors, or tools that the parent sandbox removed. Isolate at the point where the side effect happens, not just at the outer process.

3. Budget review rounds with stops and design changes in mind.
- Stopping a review early because a blocking defect was found is often the right call, but the stopped review still uses up a round.
- When a fix changes the design rather than patching a bug, plan for at least one more full review of the new design. Request extra budget explicitly instead of letting the last remaining round absorb a redesign.
- Track rounds by outcome (completed, stopped, or redesign) so the remaining budget reflects the work actually left.

Checklist before merging a chokepoint side effect:
- Caller's post-return behavior is listed, including timing.
- The side effect's latency is bounded or moved off the critical path.
- Live writes require a positive production signal.
- Dry-run and fake paths cannot be mistaken for real writes.
- Child processes cannot regain capabilities the sandbox removed.
- A review round is reserved for any design change.
