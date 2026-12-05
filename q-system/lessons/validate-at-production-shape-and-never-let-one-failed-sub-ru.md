---
id: validate-at-production-shape-and-never-let-one-failed-sub-ru
kind: pattern
title: Validate at production shape, and never let one failed sub-run discard the batch
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two failure modes often combine to make a fan-out integration time out or return nothing once it is live, even though it passed validation.

1. A probe proves only the shape it sent.
A smoke test or feasibility probe that sends a small request (one query term, a handful of results) tells you nothing about latency, rate limits, payload size or timeout behavior at the size you will actually ship. A request with an order of magnitude more terms and results can cross time budgets that the small probe never approached.
How to apply:
- Before declaring a route validated, write down the production shape: number of terms or queries, items per query, total items, concurrency, and expected payload size.
- Run the probe at that shape, or at a deliberately larger one. Record the observed latency against the caller's timeout budget, with headroom.
- If the shape changes after validation (more terms, higher limits), treat the validation as void and re-probe.
- In reviews, ask for the probe's parameters next to the shipped parameters. A mismatch is a blocker, not a nit.

2. All-or-nothing aggregation turns one slow sub-run into total loss.
When a function fans out into many sub-runs (one per term, page or shard) and raises on the first failure or timeout, every result already fetched is discarded. If those results were already paid for, the cost is wasted too. The caller sees zero results instead of most of them.
How to apply:
- Collect per-sub-run outcomes: successes, failures and timeouts.
- Return the partial results together with an explicit record of what failed. Do not raise when at least some sub-runs succeeded.
- Give each sub-run its own timeout, sized to fit inside the overall budget, so one straggler cannot consume the whole deadline.
- Raise only when everything failed, or when a defined minimum success threshold is not met.
- Emit metrics or logs for partial failures so that degradation is visible rather than silent.
- Add a test in which one sub-run hangs or errors, and assert that the others' results still reach the caller.

3. Process note.
If a code review flags all-or-nothing error handling as minor, check whether the code sits on a fan-out path with a time budget. If it does, escalate the finding before merge. On such paths that pattern decides whether the feature degrades gracefully or returns nothing.
