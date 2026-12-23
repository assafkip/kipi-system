---
id: tie-producer-limits-to-consumer-gates-and-test-the-gate-s-fu
kind: methodology
title: Tie producer limits to consumer gates, and test the gate's full verdict
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a producer (a renderer, a formatter, a serializer) feeds a downstream gate or validator that enforces more than one coupled limit (for example, maximum line width and maximum line count, or payload size and field count), a fix that addresses only one limit often just moves the overflow onto the other. Repeated review rounds that keep surfacing 'the same' failure in a new shape are a signal that you are adjusting the layout or symptom rather than the source.

How to find the source:
1. List every limit the consumer enforces and note which ones trade off against each other. Splitting or wrapping content to satisfy a width limit increases the line or item count. Truncating to satisfy a count limit can break a width or format rule.
2. Look for independent constants on the producer side that bound the same quantity the gate checks, such as a producer that allows a 220-character field when the gate rejects anything over 160. If nothing derives one number from the other, they will drift apart, and the producer can emit output the gate is guaranteed to refuse.
3. Fix this at the contract. Have the producer read its bound from the gate's configuration, or from a single shared constant. Alternatively, add an assertion that the producer's maximum is less than or equal to the gate's maximum, so a future change to either side fails loudly.

How to test it:
1. Do not stop at a test that checks the single rule you just fixed, such as 'no line exceeds N'. Those tests pass while the overall verdict still fails.
2. Add an end-to-end test that builds the real artifact at its worst case: maximum number of rows or items, the longest permitted value in every variable field, and every optional section present. Then assert the gate's actual top-level decision, such as accept, send, or valid. Do not assert an intermediate property.
3. Write that worst-case reproducer before attempting a fix, and keep it as a regression test. A small worst-case fixture is usually enough to expose an interaction between coupled limits.

Rule of thumb: if a fix touches one side of a producer/consumer boundary, ask what invariant connects the two sides. Then make that invariant explicit in code and in a test of the consumer's final verdict.
