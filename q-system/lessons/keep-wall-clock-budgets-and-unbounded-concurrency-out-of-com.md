---
id: keep-wall-clock-budgets-and-unbounded-concurrency-out-of-com
kind: pattern
title: Keep wall-clock budgets and unbounded concurrency out of commit gates
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: commits are refused intermittently by verification timeouts. The refusals cluster when many developers or agents are active at the same time, and the code under test has not changed.

Root causes to look for:

1. A time budget inside a pass/fail assertion. A test that asserts success on an operation with a fixed wall-clock limit is measuring host load as well as correctness. On a busy machine it fails even when the code is correct. The result is a flaky gate that blocks unrelated work.

2. Verification runs with no admission control. When several sessions start the full verify suite at the same moment, each run competes for CPU and I/O and slows the others. This pushes more runs past their time budgets, and those runs then retry, which adds still more load. The timeouts amplify each other.

How to fix:

- Separate correctness from performance. In pass/fail tests, assert behavior: wiring, outputs, exit status on deterministic inputs. Move latency and budget checks into a separate, non-blocking benchmark or a monitored metric.
- If a test must run under a timeout, make the timeout a generous safety net for hangs, far above normal runtime. Better still, scale it to the environment or make it configurable. Report a timeout as a distinct infrastructure outcome, not as a code failure.
- Make tests deterministic about time. Inject clocks, stub slow dependencies, and shrink inputs so the test's runtime does not depend on how busy the host is.
- Add admission control to shared verification. Use a lock, semaphore, or queue to cap how many verify runs execute at once on a host. Waiters queue instead of all running at once.
- Avoid retrying a timed-out verify immediately. Use backoff with jitter so sessions do not synchronize.
- Scope pre-commit checks to what changed, so most commits trigger a small, fast subset. Run the full suite in CI or on a dedicated runner.
- Record host load, concurrent-run count, and per-test duration with each gate result. Correlate refusals with load first, before you debug the code.

Rule of thumb: a gate that can block someone else's commit must fail only for reasons that person's change can cause and fix.
