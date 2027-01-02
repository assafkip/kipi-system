---
id: make-refusals-explicit-and-verify-handoffs-in-multi-actor-pi
kind: methodology
title: Make refusals explicit and verify handoffs in multi-actor pipelines
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When several automated actors share work items (a reviewer, a retry loop, a scheduler, a cleanup job), a component that declines to act must say so explicitly. If it exits successfully and leaves no record, every caller fills the gap with its own guess. One caller decides the work happened and spends its budget. Another decides it crashed and retries the same command, which declines again. A third decides the item is still waiting and keeps holding capacity for it. A fourth sees no failing result and concludes there is nothing to recover. Each guess is locally reasonable, and together they strand items indefinitely.

How to apply:

1. Treat 'declined' as a first-class outcome. Give it a distinct exit code or result type, and write a durable record on the item with the reason and the actor that should act next. Never encode a refusal as success-with-no-output.

2. Make callers branch on outcomes they understand and fail loudly on outcomes they don't. Don't infer state from silence or from a status string not matching a known prefix. Prefer an explicit set of states that is shared across actors, with each actor's handling of each state written down.

3. Verify handoffs instead of naming them. When an actor parks an item and points to another actor as responsible, it must confirm that the named actor will actually pick it up under its current conditions: eligibility rules, age thresholds, filters. Better still, have the receiver acknowledge or claim the item. A status that only points elsewhere can form a cycle (A defers to B, B to C, C back to A) or a dead end (C only acts after a long timeout).

4. Detect wait cycles mechanically. Model 'who is responsible for an item in state S' as a graph and check that every non-terminal state reaches an actor that acts on it unconditionally within a bounded time. Alert on items whose owner hasn't changed or acted within an SLA, regardless of what their status claims.

5. Cover the cross-feature paths in tests. When adding an exception or allowance to an existing flow, test it with items that come from every origin the flow can see, not only the origin the feature was designed around. This matters most when it interacts with an older refusal or cap rule. Add end-to-end scenarios that put an item through the whole multi-actor pipeline and assert that it reaches a terminal state.

6. When investigating stuck items, list each actor's interpretation of the item's current state side by side. Disagreement among them usually points to an implicit contract that needs to be made explicit.
