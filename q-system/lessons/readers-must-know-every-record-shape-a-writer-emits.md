---
id: readers-must-know-every-record-shape-a-writer-emits
kind: methodology
title: Readers Must Know Every Record Shape a Writer Emits
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Invariant: a stored record may suppress an action (silence) or trigger one (accuse) only for what it actually proves, and every reader that makes decisions from a record must know the full set of record kinds the writer can produce.

How to apply:

1. Enumerate writer variants explicitly. For any persisted record (receipt, log entry, status marker), list every kind of run or event that can produce it: normal, refused, failed, no-op, dry run, manual for the current period, manual for another period, corrupted or partial. Put this list in code (an enum or discriminated type) or in a schema that readers import. Do not leave it as tribal knowledge.

2. Treat promises in comments as untested contracts. If a comment claims that a variant does not affect some state (for example, that a manual run for another date does not count toward today), assume the claim holds only because no reader has relied on it yet. When you add the first reader that decides based on presence or absence of a record, check the claim against every variant. Encode it as a filter, a type, or a test.

3. For each reader, ask two questions per variant. Can this variant falsely silence an alert or a follow-up action? Can it falsely trigger one? Watch for single-slot logic, such as "one entry per period" or "first match wins", where a non-authoritative variant (a failed manual run) can use up the slot meant for the authoritative one.

4. Build test fixtures with the real writer. Hand-built records drift from what production emits: wrong field formats, missing fields, extra fields. Such fixtures cannot reveal variants the author did not imagine. Generate fixtures by calling the actual writer under each variant, or validate fixtures against the writer's schema. Likewise, never let a test pass on a field that only a test double populates. Assert only on fields the real component produces.

5. On review feedback, fix the class, not the spot. When a reviewer flags one reader of a record, list every reader of that record (search all consumers) and check each against the full variant list before responding. Repeated rounds that each fix only the named location are a signal of a missing invariant.

6. Limit review surface. Large changes that bundle several tickets cause each review pass to sample a different slice, so the same class of bug surfaces round after round. Split by concern so a reviewer can hold the whole record lifecycle (writer plus all readers) in view.

7. Do not take a prior "looks sound" as proof. If an earlier reviewer noted a variant's behavior and passed it, re-verify that note against the current set of readers. A behavior that was harmless before a decision-making reader existed may now be a bug.
