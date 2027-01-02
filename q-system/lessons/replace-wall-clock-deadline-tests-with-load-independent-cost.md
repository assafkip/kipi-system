---
id: replace-wall-clock-deadline-tests-with-load-independent-cost
kind: pattern
title: Replace wall-clock deadline tests with load-independent cost measures
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: A test that asserts an operation finishes within a wall-clock deadline measures the machine as much as the code. On a shared or heavily loaded host (several parallel test suites, CI agents sharing cores, long pre-commit hooks running at once), such a test can fail even when the change under test cannot possibly affect the measured path. It then blocks unrelated commits and trains people to retry or bypass checks.

How to recognize it:
1. The failing test's assertion is a time bound (elapsed seconds, timeout, deadline) and not a functional result.
2. The diff does not touch the code path being timed. Check the imports and call graph of the timed operation against the changed files. If there is no overlap, the failure is environmental.
3. Capture host state when it fails: load average relative to core count, and the number of concurrent test or build processes. A load far above the core count, or several heavy jobs overlapping, confirms contention.
4. Look for the real gap. Usually no test pins the operation's cost in a deterministic unit, so the deadline is standing in for one.

How to fix it:
1. Add a load-independent cost test that asserts the property you actually care about. Examples: the number of network or storage requests, the number of queries, the number of iterations or calls to an expensive dependency, or elapsed time under a simulated or injected clock. These give the same result on every machine.
2. Use fakes, counters, or instrumented clients to count operations, and assert an exact value or an upper bound.
3. Once the deterministic test exists, remove or demote the wall-clock test. Move it to a dedicated performance job on a quiet, controlled runner, or make it advisory instead of commit-blocking.
4. If a real-time check must stay in the gate, make it robust. Use generous margins, compare against a baseline measured in the same run, or skip or retry when measured system load exceeds a threshold. Log the load alongside any failure.
5. Reduce contention at the source. Limit how many heavy pre-commit or test jobs run concurrently on one host, for example with a semaphore, a queue, or a parallelism setting sized to the core count.

Principle: gate commits only on signals that the diff can change. Performance intent belongs in deterministic cost assertions. Wall-clock timing belongs in controlled environments.
