---
id: non-atomic-paired-writes-need-a-written-invariant-and-an-orp
kind: methodology
title: Non-Atomic Paired Writes Need a Written Invariant and an Orphan Detector
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: a single logical action is implemented as two separate external writes that cannot be made atomic (for example, an effect such as a state change, plus an explanatory record that also serves as a counter or audit trail). The meaning of the action lives across both writes.

Failure pattern:
1. No one writes down what must hold when only one half lands. Successive fixes reorder the two writes or add bounds and retries. Reordering never solves the problem. It only chooses which half gets orphaned. Whichever write goes second can always fail after the first succeeds.
2. A derived quantity (such as a daily budget or spend count) is computed by more than one reader from different sources. One reader takes the max of the remote records and the local intent log. Another reads only the remote records. When the write order changes, the readers diverge, and a verification step judges an action against a different number than the action itself used. Two readers of one quantity with different sources is the same hazard as two writers to one resource.
3. Each review round fixes the latest finding and adds a test that pins the new behavior. The tests encode the shape of the fix, not the rule's invariant. A test can then pass for a state the rule forbids, such as reporting success when the explanatory half failed.

How to do it instead:
- Before choosing an order, write the invariant for every partial outcome: both landed, only A landed, only B landed, neither landed. For each case, state whether it is allowed, how it is detected, and how it is repaired or reported.
- Treat ordering as a choice of which orphan you prefer, then build a detector for that orphan. Options include a reconciliation pass that finds effects without explanations (or the reverse), an idempotency key shared by both writes, or a local intent or outbox record written before the remote calls and cleared only when both are confirmed.
- Never report full success unless every write the invariant requires is confirmed. A partial write must surface as a distinct status, not as "delivered".
- Give every derived quantity exactly one source of truth and one function that computes it. Every consumer, including the action path and any after-the-fact verification, calls that function. If you combine sources (for example, remote plus local intent), do it inside that single function.
- Write tests against the invariant, not the fix. Use a fault-injection matrix that fails each write independently and asserts the invariant's required outcome for each cell. Include a test that a broken second write can never yield a plain success result.
- In review: if a third round touches the same write path, stop patching. Ask whether a written invariant exists and whether a detector covers each orphan case.
