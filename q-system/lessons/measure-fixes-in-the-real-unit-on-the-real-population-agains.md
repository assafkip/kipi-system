---
id: measure-fixes-in-the-real-unit-on-the-real-population-agains
kind: methodology
title: Measure fixes in the real unit, on the real population, against the real backend
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a performance or correctness fix keeps bouncing through review without converging, check whether the fix and its guard test are actually measuring the thing that matters. Four recurring failure modes, and how to avoid each:

1. Answer the question in its native unit. If the decision depends on a quantity only one component can compute exactly (e.g. token counts from a tokenizer, rendered size from a layout engine, cost from a planner), do not substitute a proxy derived from a cheaper unit. A conservative proxy (e.g. 'characters always bound tokens from above') is safe in direction but can be useless in magnitude: it may only clear trivially small inputs while the real workload sits well past the threshold. Before adopting a proxy bound, compute what fraction of real inputs it actually clears. If that fraction is low, expose the exact computation from the component that owns it instead of guessing.

2. Build guard-test fixtures from the real input distribution. A test can count the right thing and still be unable to fail if its fixtures never reach the regime where the bug appears. Sample or synthesize fixtures whose sizes and shapes match production data, including the long tail, and confirm the test fails against the unfixed code before trusting it to pass against the fixed code. A guard that cannot go red is not a guard.

3. Verify that the contract you depend on exists on every real implementation. If a fix routes through a batched or optimized interface, confirm that every production backend implements it, not just the test double. Silent fallbacks (feature-detect, else loop one-at-a-time) hide the gap: the 'optimized' path quietly degrades to the slow path in production. Prefer making the interface mandatory (abstract method, protocol conformance check, or a test that exercises each concrete backend) over optional duck-typed fallbacks, or at minimum log/fail loudly when the fallback is taken.

4. Align review rounds on the same measurement axis. If successive review rounds validate different layers (configuration selection, routing, which items are included) but none measures the actual cost metric (process launches, network calls, allocations), the same defect will be re-raised round after round. When a cost concern is raised, add a reproducer that counts the cost metric directly at realistic scale, keep it in the suite, and make every subsequent round re-run it.

Checklist before declaring a perf fix done: (a) is the decision made in the exact unit, or a proxy whose coverage on real data is measured? (b) does the guard test fail on the old code with realistic fixtures? (c) does every production implementation provide the interface the fix relies on, with no silent fallback? (d) does the test count the expensive operation itself, at production-like size?
