---
id: pin-pattern-based-guards-with-a-reference-table-of-shapes-be
kind: methodology
title: Pin pattern-based guards with a reference table of shapes before editing them
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a guard enforces a behavioral rule by matching a pattern (e.g. a regex over free text) against inputs, the pattern is only an approximation of the rule. Each fix for one false positive or false negative moves the boundary somewhere else, and with nothing holding the rest of the boundary in place, review cycles turn into whack-a-mole. Repeated rounds of edits to the same pattern are the warning sign.

How to apply:
1. Write the contract down in one sentence that describes the property being enforced, not the pattern (e.g. 'refuse any loop that repeatedly polls an external resource with a sleep').
2. Before touching the pattern, build a table-driven test of input shapes with an expected verdict for each. Include every syntactic variant the guard must refuse (different loop keywords, the body keyword on the same line or the next, separators like semicolons and newlines, extra whitespace, nesting) and near-misses it must allow (the keywords inside strings or comments, similar words, loops that do not poll, sleeps that are not in loops).
3. Every time a reviewer or a bug report names a new miss, add it to the table as a row. Never test only the newly reported case.
4. Run each pattern edit against the whole table. An edit is acceptable only if every row passes, which stops one fix from quietly breaking an earlier one.
5. If the table keeps growing and the pattern keeps getting more convoluted, treat that as evidence that the text pattern is the wrong tool. Move to a structural check (parse or tokenize the input and inspect the actual constructs), or narrow the contract to something a pattern can enforce reliably and document that limit.
6. Keep the table next to the guard so later maintainers inherit the full boundary and not just the latest edit.

Principle: a guard whose contract lives only in a pattern has an implicit contract. A reference set of positive and negative examples makes it explicit and checkable.
