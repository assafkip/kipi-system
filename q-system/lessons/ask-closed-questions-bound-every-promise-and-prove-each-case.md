---
id: ask-closed-questions-bound-every-promise-and-prove-each-case
kind: methodology
title: Ask closed questions, bound every promise, and prove each case exists
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change keeps drawing new review findings round after round, look for three causes.

1. Replace open-ended questions with closed ones. A safety check that asks "does this thing exist anywhere?" has no natural boundary. Every new location you think of needs its own rule, and every rule has an edge case the next reviewer will find. Reframe the check as a question with exactly one answer per item, such as "is this item identical to the canonical version at this exact location?" A closed question fails safe: anything that doesn't match is left alone, and there is no list of places to keep growing.

2. Put a limit on every promise in the spec, in both directions. Each sentence added to answer a review comment ("X and Y also count") is a new commitment that reviewers will test. Unbounded wording invites the next finding. For each guarantee, state what it covers, what it explicitly does not cover, and what happens outside that boundary. This applies to refusals too. "Skip it and log why" only settles a review if the spec lists which skip reasons are accepted outcomes. Otherwise every logged skip looks like a defect. Write down the expected-and-acceptable skips, such as oversized items or known-benign files that match a sensitive pattern, so reviewers can check behavior against them.

3. Make every rule justify itself with evidence that its case occurs. Before writing or keeping code for an edge case, run a read-only census of the real population the tool will act on. Count how often each case appears. For cases with zero occurrences, either drop the special handling and let the closed question's conservative default cover them, or reduce them to a single generic refusal. Put effort into the cases that actually occur. Repeat the census when the population changes, and record the date and scope so the numbers can be rechecked.

Practical loop: define the closed predicate, bound the spec including accepted non-actions, run the census, delete rules for cases that don't occur, and test against the cases that do. When a review finding quotes a spec sentence, first ask whether that sentence should have been bounded or removed, rather than adding more code.
