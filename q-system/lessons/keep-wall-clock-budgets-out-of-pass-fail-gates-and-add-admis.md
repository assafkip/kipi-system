---
id: keep-wall-clock-budgets-out-of-pass-fail-gates-and-add-admis
kind: pattern
title: Keep wall-clock budgets out of pass/fail gates and add admission control to shared verification
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: commits or merges get refused intermittently because verification times out, and the failures cluster when many sessions or agents are active at once. Two separate defects usually combine to cause this.

1. A wall-clock budget is hidden inside a correctness assertion. A test runs a component that has a fixed time budget and asserts success, such as exit code 0. The test then passes or fails based on how loaded the host is, as well as on the code. Under contention it fails for reasons the code under test does not control, and it blocks work that is unrelated to it.
How to fix it:
- Separate correctness from timing. In correctness tests, inject a clock, mock the slow dependency, or set the budget high enough that load cannot reach it. Assert on behavior: the component is wired up, it is invoked, and it handles the timeout path correctly when you force that path on purpose.
- If latency matters, put it in its own performance check that is clearly labelled. Run that check on controlled hardware or with load-aware thresholds, and do not make it a hard blocker on every commit.
- When a budget-bound step times out, report it as a distinct status, such as 'inconclusive/timeout' rather than 'fail'. Callers can then retry or escalate instead of treating it as a real regression.

2. Shared verification has no admission control. Many sessions start the full pre-commit verify at the same moment. Each run consumes CPU and IO and slows down the others. That pushes more of them past their timeouts, which leads to retries, which adds more load. The timeouts amplify each other in a positive feedback loop.
How to fix it:
- Gate verify runs with a host-wide concurrency limit, such as a counting semaphore or lock file, or a small job queue. Size it to the machine's cores and memory. Excess runs wait in the queue, and time spent waiting does not count against any test's budget.
- Make retries back off with jitter so that synchronized retries do not hit the host together.
- Do less work per run. Scope verification to the changed surface, cache results keyed by content hash, and defer the expensive full suites to a single serialized or CI stage.
- Make contention visible. Log queue wait, concurrent run count, and host load next to each timeout, so capacity failures can be told apart from code failures at a glance.

Diagnostic heuristic: if a gate's failures correlate with time of day or with the number of active sessions rather than with specific changes, suspect a hidden timing dependency plus unbounded concurrency. Fix both. Removing only one tends to just move the failure somewhere else.
