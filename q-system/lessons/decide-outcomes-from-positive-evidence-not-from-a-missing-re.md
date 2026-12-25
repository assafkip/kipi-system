---
id: decide-outcomes-from-positive-evidence-not-from-a-missing-re
kind: pattern
title: Decide outcomes from positive evidence, not from a missing record
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: code often infers an item's final state from a missing record. 'No success row, so it failed.' 'Not in the failure list, so it succeeded.' That inference only holds if the record you consult is complete. Logs can drop writes after a real success. Lists can be capped, evicted, truncated, or paginated. When the record is incomplete, the wrong branch runs. You get duplicate sends, retries of work that already finished, or silently lost items reported as delivered.

How to apply:
1. For every 'not found means X' branch, state the completeness guarantee it depends on. If you can't name a mechanism that makes the record exhaustive for the full lifetime you care about, the branch is a defect.
2. Decide state from something written affirmatively, at the moment the outcome happens, to a store that is append-only and never evicted. Keep an explicit terminal-state field per item (pending, succeeded, failed). An unknown item should resolve to 'unknown', not to either outcome.
3. Treat 'unknown' as its own state. Reconcile it, query the source of truth, or hold it. Never fold it into success or failure by default.

Fixing the class, not the number:
- If a review finds that a bounded structure loses entries, don't raise the bound. A bigger cap only moves the failure later and makes it rarer and harder to reproduce.
- Ask a different question: which record is written exactly once and never removed? Rebuild the logic on that record. If none exists, create one.
- If several fixes in a row keep the same 'absence decides' shape, stop patching. The design premise is wrong.

Testing:
- Don't write boundary tests at 'old limit + 1'. They pass under any larger limit, so they lock in nothing.
- Test the property itself. Simulate a lost success record and assert no duplicate action. Simulate an item missing from a capped list and assert it is not reported as succeeded. Run volumes far past any configured bound, or parameterize the bound and show the outcome doesn't depend on it.
- A good test fails for every bounded-history implementation, not just the original one.
