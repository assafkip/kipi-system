---
id: guarding-side-effects-placed-at-a-send-chokepoint
kind: methodology
title: Guarding side effects placed at a send chokepoint
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you add a side effect such as an external write or API call at a chokepoint that every outbound action passes through, treat it as a new participant in the caller's control flow, not as a bolt-on.

1. Map the full caller contract before you design. Read what the caller does after the chokepoint returns normally, not just how it handles exceptions. A side effect at a send point has at least two contracts with its caller: (a) its failure behavior (what it raises, what it swallows, how an uncertain outcome is reported) and (b) its latency and timing (whether a time-sensitive step comes right after a normal return). A design that never raises can still break the caller by being slow. Write both contracts down and check the design against each.

2. Gate live writes on a positive production signal, not on the absence of a test signal. A guard like "refuse when running under the test runner" treats every other context as production: review checkouts, parallel worktrees, temporary verification copies, and dry-run modes whose stub dependencies fake a successful upstream call. Require an explicit property on the call itself, such as "this run is in the production tree and a real upstream write is intended". Default to refusing when that property is missing.

3. Don't assume the reviewer's sandbox contains the code under review. If the code launches its own subprocesses or agents, those children may reload credentials, connectors, or network access that the parent sandbox removed. Trace what each child process can reach, and apply the same live-write gate inside the child.

4. Budget review rounds for aborted reviews. Stopping a review early because a critical defect was found is correct, but it still uses up a round. When a round is stopped, re-plan the remaining rounds right away. If a design change is still pending, reserve a round to verify it after it lands, so that it is not squeezed into the final round.
