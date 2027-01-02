---
id: isolate-test-fixtures-that-touch-shared-global-state-in-both
kind: methodology
title: Isolate test fixtures that touch shared global state in both directions
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When tests read machine-wide state such as the process table, open ports, temp directories, or environment-level resources, isolation has to run both ways. Scoping your own assertions so that foreign activity does not disturb them is only half the job. Your fixtures must also be invisible to every other consumer of that state, including the production code paths that other suites exercise. If a suite spawns fake processes that match a default discovery pattern, another suite counting matches of that pattern can fail intermittently, even though neither suite changed.

How to apply:
1. Make the contract explicit. Write down that fixtures must not match any default selector, pattern, or name used by real code. Give fixtures a unique tag or namespace that real discovery logic can never match, not only a tag that your own assertions filter on.
2. Enforce it mechanically. Add a check, such as a lint rule, a helper that creates fixtures with the tag applied, or an assertion at fixture setup, so the rule cannot erode silently.
3. Prefer injecting the state over reading it globally. Let code under test take a pattern, root, or provider parameter so tests can point it at a private scope instead of the real machine.
4. Treat concurrent test runners as a trigger, not the cause. When tests run in parallel, for example in a thread pool, any suite that reads global state can race other suites. A pass on one run proves nothing, because the result depends on scheduling. Either fix the isolation, or mark such suites as serial or exclusive in the runner until it is fixed.
5. Reproduce the CI concurrency model locally before pushing. Run the same set of suites with the same overlap and parallelism that CI uses, not ad-hoc batches. Do this on a machine quiet enough that unrelated timeouts do not drown the signal. If the local run is noisy, say that the result is inconclusive rather than counting it as a pass.
6. When a suite goes red that your change did not touch, look first for shared global state and parallel scheduling before suspecting the code under review. Then add a regression test that runs the two suites concurrently.
