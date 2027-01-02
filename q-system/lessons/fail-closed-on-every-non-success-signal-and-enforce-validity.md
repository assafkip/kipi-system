---
id: fail-closed-on-every-non-success-signal-and-enforce-validity
kind: pattern
title: Fail Closed on Every Non-Success Signal, and Enforce Validity Rules Wherever Verdicts Are Consumed
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated check (a reviewer, a validator, a gate) produces a verdict that grants permission to proceed, two hidden weaknesses tend to combine: success is inferred from the absence of one specific known failure, and a rule about which verdicts are valid is enforced only where verdicts are tallied, not where they are acted on. An outside degradation (exhausted quotas, a fallback to a weaker or tool-less checker, truncated input) then turns a low-quality verdict into a real approval.

How to apply:

1. Treat only an explicit, positive success signal as permission. Do not write logic of the form 'if the result is the known-bad code, block; otherwise proceed.' Crashes, timeouts, signals, unexpected codes and malformed output must all block or retry. Write the check as an allowlist of success outcomes, never a denylist of failure outcomes.

2. Don't let tests share the author's assumptions. If the tests use only the one failure value the author had in mind, they will always agree with the code. Add cases for arbitrary non-zero codes, crash-style codes, empty output and garbled output, and assert that each one fails closed.

3. Attach validity rules to the verdict itself, not to one consumer. If a rule says a verdict from a degraded source (for example, a checker that could not inspect the full input or lacked its tools) does not count, list every place that reads or acts on verdicts: counters, merge gates, retry budgets, escalation steps, notifications. Enforce the rule in each one, ideally through one shared function that every consumer must call. Add a test per consumer proving that a degraded verdict cannot trigger its action.

4. Make degradation visible and non-consuming. When a fallback chain reaches a weaker checker, mark the result as degraded. A degraded result must not use up scarce resources such as a single allowed re-review, an approval slot or a retry budget. Prefer to stop and report 'unable to verify' over returning a verdict.

5. Watch shared external dependencies. If several checkers depend on the same credentials, quota or provider, they can all fail at once. Monitor quota and credit state, alert before exhaustion, and treat simultaneous fallback across the chain as an incident, not normal operation.

6. In root-cause analysis, check whether the triggering incident exercised a gap you had already identified. If an environmental event hit exactly the weakness under repair, take that as evidence the fix must cover all consumers, and test it by simulating the same degradation end to end.
