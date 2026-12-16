---
id: fix-the-mechanism-not-the-review-comment-avoiding-repeat-rev
kind: methodology
title: Fix the Mechanism, Not the Review Comment: Avoiding Repeat Review Failures
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change fails review more than once for the same class of problem, the usual cause is that each fix answered the reviewer's words instead of the underlying mechanism. Three habits stop the cycle.

1. Understand how the thing you are calling decides what to do before you move or wrap it.
Review feedback like "call X here" describes a symptom. Before you act on it, read how X actually behaves. Some functions depend on implicit context: the identity or location of the caller, registration in a config or allowlist, ambient state, decorators, or naming conventions. If X keys off any of these, refactoring the call into a helper, wrapper, or different module can quietly turn it into a no-op. The code still looks correct at the call site.
- Ask: what inputs, explicit or implicit, does this function use to decide whether and how to act?
- If behavior depends on caller identity or external registration, either update that registration or pass the needed context explicitly.
- Prefer explicit parameters over implicit contracts. Where an implicit contract must stay, document it at the function's definition.

2. Carry structured data in structure. Do not re-derive it from prose.
If one component already knows a set of facts (for example, which rules failed and why), attach them to the result or exception as typed fields. Do not format them into a message and parse them out again downstream. Parsing human-readable text is fragile:
- Any delimiter you choose (a prefix phrase, a separator like "; ", a newline) can also appear inside the content, especially when the content contains free-form or generated text.
- Each "fix" to the parser trades one failure for another. Adding counts or extra heuristics to compensate is a sign the design is wrong.
- Once a sibling field shows structured data being carried already, extend that structure rather than inventing a string protocol.
Rule of thumb: messages are for humans. Programs should read fields.

3. Test the effect, not the call.
A test that mocks or spies on a function and asserts it was called with certain arguments proves only that the call happened. It cannot catch a call that silently does nothing. Assert the observable outcome instead: the record was written, the metadata is present on the output, the state changed. If a reviewer asks for an effect-based assertion, treat it as a blocking requirement. A call-recording test is exactly what let the no-op through.
- Good check: temporarily break the mechanism, for example by making the function a no-op. If your test still passes, it is testing the wrong thing.

Process guidance for handling review feedback:
- Restate each comment in terms of the mechanism ("the outcome Y must actually happen"), not the literal instruction ("call X").
- Before resubmitting, check every earlier review request explicitly, including requests about tests.
- When the same area fails twice, stop patching. Find which of the three patterns above applies and fix that root cause.
