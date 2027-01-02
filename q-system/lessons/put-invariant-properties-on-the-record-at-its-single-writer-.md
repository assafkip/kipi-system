---
id: put-invariant-properties-on-the-record-at-its-single-writer-
kind: pattern
title: Put Invariant Properties on the Record at Its Single Writer, Not in Path-Walking Readers
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a check must hold for every downstream use of some data (e.g., 'is this item cleared for release?'), avoid implementing it as a reader that walks provenance links at read time. Provenance is a graph: each new route by which data can arrive (a rendered page, a derived file, a manually created entry) requires yet another walker, and reviewers will keep finding paths the check does not follow. Each fix closes one path and exposes the next.

Pattern:
1. Identify the token that every downstream consumer already reads (the record, row, or object the gate inspects anyway).
2. Identify the single writer that creates that token. If there are several, consolidate to one.
3. At that writer, resolve the source once and copy the required property onto the token. Refuse or flag the write if the property is missing or disallowed.
4. Make the gate read one field on the token instead of following links.

Methodology before the first push:
- Enumerate every writer of the governing field (creation-time ingest, in-place setters, manual edits) and every reader (automated gates, human operators). Write the rule where it applies to all writers, or enforce it at the one shared chokepoint. Placing rule text in only one writer leaves the others as gaps for later review rounds.
- Enumerate every input route into the token, not just the one you are fixing.
- When your logic depends on a field that one tool writes and another consumes, read both tools to learn their canonical execution order and the conditions under which the field is populated. Do not assume the field exists.
- Write tests that run the real tools in their real order. Avoid hand-constructing fixture shapes that may never occur in practice, because such fixtures hide ordering bugs.

Signal to watch for: if successive review rounds each find a new bypass path for the same check, stop patching readers and move the property onto the token at its writer.
