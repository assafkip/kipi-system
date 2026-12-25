---
id: prove-the-end-to-end-path-first-not-last
kind: methodology
title: Prove the End-to-End Path First, Not Last
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Before building or merging individual pieces of a multi-part change, stand up a full end-to-end check that exercises the real path from input to final outcome. Run it at the start, even if most stages are stubbed or failing, and keep running it as each piece lands.

Why: Testing each change in isolation confirms that the pieces work alone, but it says nothing about whether they work together. Integration gaps such as mismatched contracts, missing wiring, wrong assumptions about data shape, and environment differences stay hidden until the whole system runs. If that first full run happens at the end, every gap it reveals forces another full review-and-merge cycle at the most expensive point in the schedule.

How:
1. Define the proof up front. Write down the single observable outcome that shows the whole feature works, and script or automate a check for it.
2. Build the skeleton first. Connect every stage with the thinnest possible implementation, so the end-to-end check can run on day one, even if it fails.
3. Treat the failing check as the backlog. Each failure points at the next missing or broken piece, so work it down in order.
4. Gate merges on the check. Before merging any piece, run the end-to-end check, not only that piece's unit tests. Prefer integrating on a shared branch over shipping fragments that have only been verified on their own.
5. Ship only on green. The feature is done when the full proof passes against a realistic environment, not when every isolated piece passes.

When to skip: For trivial or self-contained changes, isolated tests already exercise the real path. Building a separate end-to-end harness for those adds cost without reducing risk.
