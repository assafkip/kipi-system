---
id: treat-pre-execution-hook-timeouts-as-silent-refusals
kind: pattern
title: Treat Pre-Execution Hook Timeouts as Silent Refusals
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When every command passes through a chain of pre-execution hooks (policy checks, validators, linters), the chain's total latency becomes part of each command's critical path. Under load, any one slow hook can exceed its timeout, and most hook frameworks treat a timeout as a denial. The result is that a permitted command gets refused for capacity reasons, not policy reasons, and it looks the same as a real block.

The failure gets worse when the refusal message does not say which hook timed out. The operator, or an automated agent, cannot tell a policy denial from a slow check and cannot find the culprit. Retrying is the only move left, and retry budgets are often small, so the task fails even though nothing was actually wrong.

How to prevent it:
1. Keep the per-command hook set small. Run only hooks that must gate execution synchronously, and move audits, telemetry, and advisory checks off the blocking path (async or post-execution).
2. Budget latency for the whole chain, not just each hook. Measure p95/p99 under realistic concurrency and alert when the chain gets close to the timeout.
3. Decide deliberately what a timeout means. For hooks that are not safety-critical, fail open or fail with a distinct, retryable status. Reserve fail-closed for hooks whose absence is truly unsafe.
4. Make every refusal self-describing. Include the hook's identity, the reason (denied vs. timed out vs. errored), and the elapsed time, so the caller can tell a policy block from a capacity problem and route a fix to the hook's owner.
5. Give callers a separate retry policy for timeouts: backoff with jitter, and a budget that is separate from the budget for real failures.
6. Review hook inventories regularly. Hooks pile up over time, and each addition quietly raises the latency floor for every command.

Diagnostic heuristic: if a command that should be allowed fails intermittently at a pre-execution gate, and the failure goes away on retry or at quiet times, suspect hook-chain capacity before suspecting policy.
