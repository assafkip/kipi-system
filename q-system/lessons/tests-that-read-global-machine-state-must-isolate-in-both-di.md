---
id: tests-that-read-global-machine-state-must-isolate-in-both-di
kind: pattern
title: Tests that read global machine state must isolate in both directions
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a test suite counts or inspects shared machine-wide state (process table, open ports, temp directories, lock files, env-wide registries), scoping only its own reads is not enough. A suite usually filters what it observes so foreign processes or artifacts cannot inflate its counts, but it rarely guarantees the reverse: that the fakes, stubs and fixtures it creates stay invisible to other suites that query the same global state with their default selectors. That one-sided isolation is an implicit contract no one writes down or checks.

How to apply:
1. Treat isolation as bidirectional. For every fixture that leaves a footprint in global state, ask two questions: can foreign state leak into my observations, and can my state leak into anyone else's? Design fixture names, command lines, paths or labels so they cannot match the production or default selection patterns other code uses (for example, avoid fixture process names that the real matcher would pick up, or put them under a unique namespace the default pattern excludes).
2. Make the contract explicit and enforced. Add a check, a shared fixture helper or a lint rule that asserts fixtures carry a unique tag and do not match the default matchers. Don't rely on convention.
3. Recognise concurrency as the trigger. If the test runner executes suites in parallel (thread pools, sharded workers), suites that read global state race each other, and whether a run fails depends on scheduling. A green run at a nearby commit with the same test code is not evidence of correctness. It may just be lucky timing. When a suite fails that the change did not touch, suspect cross-suite interference before suspecting the change.
4. Choose a mitigation tier. Best: remove the global read entirely by injecting the state source or scoping it per-test (per-test namespaces, process groups, sandboxes). Next: tag-and-filter in both directions. Fallback: mark global-state suites as mutually exclusive or serial in the runner, and declare that requirement where the runner reads test declarations.
5. Reproduce CI's concurrency locally before pushing. Run the interacting suites with the same overlap and parallelism model CI uses, not in separate or differently-batched runs. Make sure the local machine isn't overloaded. If a local gate run is dominated by unrelated timeouts or resource exhaustion, treat it as no signal rather than a pass, then rerun the relevant subset in isolation-plus-overlap conditions.
6. In root-cause reviews of flaky or surprise failures, separate the latent defect (one-way isolation), the environmental trigger (parallel scheduling) and the process gap (local verification that didn't mirror CI). Fix each one so the same class of failure can't recur through a different suite pair.
