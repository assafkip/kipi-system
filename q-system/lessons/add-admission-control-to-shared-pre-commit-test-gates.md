---
id: add-admission-control-to-shared-pre-commit-test-gates
kind: pattern
title: Add admission control to shared pre-commit test gates
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a commit is blocked because the pre-commit test gate fails over and over, and the failing tests have nothing to do with the change. Treat that as a capacity problem until proven otherwise, not a code problem.

Mechanism: when several committers (people, CI jobs, or automated agents) run the gate at the same moment on one host, and each run starts its full parallel worker pool sized to the machine's CPU count, the host ends up oversubscribed many times over. Tests that assert wall-clock timeouts, wait for readiness with deadlines, or depend on scheduling latency then fail because of contention. The failures look random and land outside the diff. Retrying makes it worse, because every retry adds more load.

Amplifier: per-test setup that is expensive, such as starting a fresh subprocess, environment, or interpreter for each test (tens of seconds each), makes every gate run longer. Longer runs overlap more with other committers' runs, so the contention window grows.

How to diagnose:
1. Compare the failing tests against the diff. If they don't overlap and they pass when run alone, suspect load.
2. While the failures happen, check host load average and the number of concurrent gate processes against the CPU count.
3. Look for timing-sensitive assertions among the failures.
4. Profile per-test setup time to find setup that is repeated when it could be shared.

How to fix:
1. Add admission control. Put a host-wide semaphore or lock (file lock, token pool, or queue) around the gate so only K runs execute at once. Make later committers wait instead of all running together.
2. Budget parallelism globally. Size each run's worker count from the CPUs actually free (total CPUs divided by active runs), not from the total CPU count.
3. Amortize expensive setup. Start long-lived helper processes once per worker or session and reuse them, or replace them with in-process fakes for tests that don't need the real thing.
4. Make timing-sensitive tests robust. Scale their deadlines by a load factor, or move them to a serialized or isolated lane.
5. Scope the gate. Run tests selected by the diff before commit, and leave the full suite to a later stage that has dedicated capacity.
6. Classify failures. When a gate fails outside the diff under high load, label it infrastructure and route it accordingly, so committers don't loop on retries.

Principle: a shared verification gate is a shared resource. Without admission control, its reliability drops as the number of concurrent users rises, and contention starts to look like code regressions.
