---
id: fix-the-class-not-the-reproduced-site-centralize-exactly-onc
kind: methodology
title: Fix the Class, Not the Reproduced Site: Centralize Exactly-Once Gates for Permanent Side Effects
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a review finds a bug in one place, such as a permanent, non-idempotent write (a comment, notification, ledger entry, or email) that can fire twice because it is gated on a condition that does not actually guarantee exactly-once. The fix repairs the one site the reviewer reproduced. The next review round finds the same defect at a neighbouring site, and so on, one site per round.

Why it happens:
1. Fixes target the instance, not the class. A finding usually names a rule ("permanent writes must be gated on an exactly-once verdict"), but the repair and its red-first test are built from the single reproduction. That test proves one site and says nothing about the others. Incremental (delta) reviews then expose the remaining sites one at a time.
2. The rule lives in several places. When multiple code paths each do "perform transition, decide whether to emit permanent side effect, continue," each path carries its own copy of the gating logic. Copies drift. One helper may collapse distinct result codes, for example treating "I performed it" and "it was already done" as equivalent "success." That reopens the duplicate-write race the other copies avoid.
3. Failure direction is chosen per call. The module may have a stated policy, such as fail closed on ambiguity. Individual fixes still pick their fallback ad hoc, and some of them fail open.

How to respond:
- When a finding describes a rule, enumerate every site the rule applies to before writing the fix. Search mechanically for every call that performs the side effect and every branch that gates it. Record each site with its current gate and whether that gate is exactly-once. Put this inventory in the fix description.
- Write the regression test against the class. Parameterize it over every path that can emit the side effect, or assert at the shared chokepoint. Do not test only the reproduced path.
- Create one chokepoint. Route all "transition, then permanent side effect" flows through a single function. That function owns the exactly-once decision, and callers cannot bypass it. Gate only on the outcome that means "this call performed the transition." Never gate on "the state is now as desired," because a concurrent or retried caller also observes that.
- Keep distinct outcome codes distinct. If a lower layer documents that two success codes must not be merged, do not merge them in convenience helpers. Prefer an explicit enum or result type over a boolean "landed" check.
- Derive fallback behaviour from the module's declared policy. Encode that policy in the chokepoint so ambiguity takes the documented direction by construction (for example, skip the permanent write). Individual call sites should not decide it.
- Treat a repeat finding as a structural signal. If the same class of defect appears in two consecutive review rounds, stop patching sites. Do the inventory and the consolidation before the next round.
- Leave a short comment at the chokepoint explaining the race it prevents. Future editors then know why the gate is strict.

Checklist for any fix to a permanent or non-idempotent side effect:
- Have I listed all emitters?
- Is there exactly one gate?
- Does the gate distinguish "I did it" from "already done"?
- Does ambiguity follow the module's failure policy?
- Does the test cover every path?
