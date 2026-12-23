---
id: enumerate-every-input-before-the-first-review-round
kind: methodology
title: Enumerate Every Input Before the First Review Round
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change adds a check, filter, or selection that depends on a set of inputs (files, config values, environment state, upstream data, etc.), list those inputs before design review begins instead of leaving them for reviewers to find.

What goes wrong: the first brief describes the design but leaves the inputs unstated. Each review round then turns up one more input the logic missed. The change goes through several rounds and can hit any cap on review iterations. In effect the reviewer builds the input list for you, one item per round.

How to prevent it:
1. Before writing the design or brief, make an inputs table with one row for every input that affects the selection logic or the check.
2. Give each row at least these columns:
   - The input itself and where it comes from.
   - What happens when a change modifies this input. Is it detected? Does it trigger re-evaluation?
   - What happens when this input is missing, unreadable, or malformed. Fail closed, fail open, or error?
3. Put the table in the first-round brief and ask reviewers to challenge it directly: 'Is any input missing? Is any row's behavior wrong?'
4. Treat a missing row as a design defect, not as a review nit.
5. Apply the same discipline in reverse for anything that consumes the output. List every reader or consumer up front. A missed input and a missed consumer are the same failure seen from opposite sides.

Signal to watch for: if two review rounds in a row each find a new input or consumer, stop iterating on fixes. Write the complete table first, then continue the review.

Why it works: written out as a list, the set of inputs is easy to check for gaps all at once. Left implicit, it gets discovered one piece at a time. That turns an open-ended review loop into a single pass against a checklist.
