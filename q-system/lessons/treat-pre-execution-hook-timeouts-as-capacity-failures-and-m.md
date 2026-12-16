---
id: treat-pre-execution-hook-timeouts-as-capacity-failures-and-m
kind: pattern
title: Treat pre-execution hook timeouts as capacity failures and make refusals attributable
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a command gateway runs a chain of pre-execution hooks (policy checks, validators, guards) before every command, two problems can combine into a hard blocker.

1. Capacity: the hooks run serially or in aggregate on every invocation, so total latency grows with the number of hooks and with system load. If any single hook exceeds its timeout, the gateway typically fails closed and refuses the command, even though the command itself is permitted. Under load this turns into repeated, seemingly random refusals of legitimate work.

2. Implicit contract: the refusal message usually says only that a hook timed out or blocked the call, without identifying which hook. The operator inside the session cannot see, disable, or tune the offending hook, so the only available action is to retry. If the task has a retry budget, a few consecutive timeouts exhaust it and the work stalls.

How to prevent and handle it:
- Budget hook latency explicitly: measure per-hook p95/p99 under realistic load, and keep the sum well below the per-call timeout. Remove or consolidate hooks that do not need to run on every command; scope them by command pattern instead.
- Distinguish timeout from denial: a hook timing out is an infrastructure fault, not a policy decision. Report it differently, and decide deliberately whether it fails open or closed per hook based on its risk.
- Make every refusal attributable: include the hook identifier, the reason (timeout vs. explicit deny), and elapsed time in the message returned to the caller, so it can be diagnosed without access to the host configuration.
- Prefer fewer, cheaper, cached checks; move expensive validation to asynchronous or batch stages where possible.
- For automated agents or scripts: classify hook timeouts as transient, retry with backoff and jitter, and when the retry budget is exhausted, stop and escalate with the collected refusal details rather than silently failing. Preserve completed work (e.g., commit locally) so only the blocked step needs to be redone.
- Monitor hook timeout rates as an alerting signal; a rising rate indicates capacity pressure before it causes blocked work.
