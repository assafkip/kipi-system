---
id: track-delivery-per-item-not-per-send-when-one-logical-unit-s
kind: pattern
title: Track delivery per item, not per send, when one logical unit spans multiple transmissions
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: one logical batch of items (a list, a digest, a set of records) may be split across several physical transmissions because of size limits, chunking, or rate limits. Tracking it with a single yes/no 'delivered' flag creates an implicit contract that does not hold. A batch can be partly delivered, and every status signal the transport gives you (sent, failed, deferred, retried, duplicate) describes one transmission, not the items inside it.

Why patching fails: if state is kept at the batch level, every fix has to translate 'this transmission succeeded or failed' into 'all items are done or not done'. Each new failure path needs its own translation:
- the remainder is lost
- the process crashes mid-batch
- the remainder is held back or deferred
- a retry resends the first part

Fixing one path usually exposes or creates the next. Repeated fixes in the same area are the sign that the state model is wrong, not that one branch is wrong.

How to do it:
1. Model delivery state at the smallest unit the user cares about (the item), not the unit the transport moves (the message or chunk).
2. Keep an explicit mapping from each transmission to the item IDs it carries. When a transmission is confirmed, mark exactly those items delivered. When it fails or is deferred, leave exactly those items pending.
3. Derive batch status from item status (all, some, or none delivered). Never store it as an independent flag.
4. Make retries operate on pending items only. Make them idempotent per item so a resend cannot double-count or duplicate.
5. Persist item state before and after each transmission so a crash mid-batch can resume from the true remainder.

Testing:
Write one general invariant test instead of one test per failure path: after any sequence of events, the set of items the recipient actually received equals the set the system records as delivered. Drive it through injected faults:
- partial send
- crash between chunks
- deferred remainder
- duplicate retry
- reordering

Check the invariant every time. A property-based or fault-injection harness fits well here. The point is to compare recorded state with observed reality at item granularity.

Review heuristic: whenever a payload can be split by the transport, ask what the source of truth is for each item. If the answer is a per-send status, the contract is implicit and will break.
