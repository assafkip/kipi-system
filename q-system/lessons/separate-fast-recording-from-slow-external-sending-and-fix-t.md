---
id: separate-fast-recording-from-slow-external-sending-and-fix-t
kind: methodology
title: Separate fast recording from slow external sending, and fix the property instead of the reported line
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: repeated review rounds on one function each find a new failure, and some new failures are caused by the previous round's fixes. That means the function has a design flaw, not a list of separate bugs.

1. Do not make one code path both record and send. Recording an event (an entry, a request, a notification intent) must usually be fast and must never fail its caller. Sending to another system is slow and can fail. If both run in one call, every property of the send becomes a property of the caller: locking, timeouts, retries, batching, and the definition of 'sent'. Split them. The caller writes a durable record and returns. A separate worker or scheduled step reads pending records, sends them, and marks them. The caller's latency and success then no longer depend on the remote system.

2. Never hold a lock across a call to another system. Widening a lock to cover read, send and mark will stop duplicate sends. It also makes the lock wait as long as the slowest send. A timeout on the remote call does not bound how long other callers wait to get the lock. To prevent duplicates without that coupling, claim records atomically before sending: mark them in-flight with an owner and a lease expiry, using a short local transaction. Then send without holding any lock. Then mark them sent, or release the claim. If you must lock, put a timeout on acquiring the lock as well as on the call.

3. Write the property down and test it, instead of patching the line a reviewer named. State the invariant in one sentence covering every dimension. Example: 'an item is recorded in bounded time regardless of the remote system, sent at most once per batch, and marked sent only when the recipient can actually see it.' Write one test per clause:
- The recorder returns within its bound while the remote system hangs.
- Two concurrent senders produce exactly one delivery.
- A failed or partial send leaves the item pending, not marked sent.
- Content correctness: the batch contains exactly the intended items.

Re-run the whole property suite after every fix. A fix for one clause (for example a send timeout) can silently break another (for example lock wait time).

4. Process signal: if a second review round finds a new defect in the same function, stop patching. Ask which property is unstated and which responsibilities are fused. Then restructure before the next round.
