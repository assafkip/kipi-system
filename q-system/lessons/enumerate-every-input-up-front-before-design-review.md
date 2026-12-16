---
id: enumerate-every-input-up-front-before-design-review
kind: methodology
title: Enumerate Every Input Up Front Before Design Review
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change computes something from a set of inputs, such as a selection, a cache key, a validity check, or a dependency read-set, the design brief should list those inputs explicitly from the start. Do not leave the list implied by the design.

Symptom: review goes many rounds, and each round finds exactly one input the logic did not handle. At that point the reviewer is building your input inventory for you, one item per round. This is slow and costly, and it often hits review-round limits before the work converges.

How to apply:
1. Before writing or reviewing the design, build an inputs table with one row for each input that feeds the computation and each input that feeds the check guarding it.
2. For each row, state two behaviors: (a) what happens when a change modifies this input, and (b) what happens when the input is missing, unreadable, or malformed.
3. Mark any row where either behavior is unspecified. Those rows are your open design questions, so resolve them before asking for review.
4. Include the table in the first review request. Reviewers can then check the table for completeness and correctness instead of discovering inputs piecemeal.
5. Do the same on the consumer side: list every reader or dependent of the output, not only every input. A missing reader and a missing input are the same failure seen from opposite sides.

Signal to watch for: if a second review round turns up another unaccounted input, stop iterating on fixes. Build the full table, then continue. In practice, once the table exists, the remaining major findings tend to disappear.

Rule of thumb: a design that says 'it depends on X' without listing every X is not ready for review.
