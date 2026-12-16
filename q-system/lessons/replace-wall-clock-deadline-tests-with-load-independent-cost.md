---
id: replace-wall-clock-deadline-tests-with-load-independent-cost
kind: pattern
title: Replace wall-clock deadline tests with load-independent cost assertions
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a test that asserts an operation finishes within a wall-clock deadline fails intermittently and blocks commits whose changes cannot affect that operation. The failures come from load on the machine, not from the code being committed. They are most common when several parallel pipelines, agents, or pre-commit runs share a host. At the time of failure, a load average far above the core count and many concurrent test processes confirm the cause.

Why it happens: elapsed time depends on CPU contention, I/O, and scheduling, as well as on the code. A deadline test standing in for a missing cost test is measuring the environment. Its pass/fail signal is weakest exactly when the most work is being committed.

How to diagnose:
1. When a timing test fails, record system load (load averages, the number of concurrent test or build processes) before rerunning anything.
2. Check whether the failing change can reach the timed code path. Compare the files the change touches with the modules the timed operation imports or calls. If they don't overlap, the failure is environmental.
3. Rerun the test in isolation on an idle machine. If it passes comfortably, the test is load-sensitive, not catching a regression.

How to fix:
1. Identify what the deadline was meant to protect, usually something like 'this operation must not do N+1 requests' or 'must not scan the whole dataset'.
2. Add a test that pins that property in a unit that load cannot change:
   - count outbound requests, queries, or calls through a fake or instrumented client and assert an upper bound;
   - use a simulated or injected clock, and assert simulated time or the number of sleeps and retries;
   - assert algorithmic work, such as items visited, pages fetched, or bytes read.
3. Once the deterministic test exists, either remove the wall-clock assertion or demote it:
   - move it to a separate performance suite that runs on dedicated or quiet hardware;
   - or loosen it to a generous sanity ceiling and mark it non-blocking for commits.
4. If a timing check must stay in the commit gate, make it relative (compare against a baseline measured in the same run). Or skip or retry it when system load exceeds a threshold, and log the load each time it is skipped or retried.

Prevention:
- Treat any commit-gate test that asserts elapsed time as a smell. During review, ask what cost it is really guarding and require that cost to be asserted directly.
- Limit how many heavy pre-commit or test runs can share one host at once. Or give each its own CPU budget so parallel lanes don't push each other over the deadline.
- Classify recurring failures that don't depend on the change as a missing deterministic test, not as flakiness to retry past.
