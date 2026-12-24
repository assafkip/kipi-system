---
id: define-the-unit-of-analysis-before-matching-text-patterns
kind: methodology
title: Define the unit of analysis before matching text patterns
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a single pattern-matching pass does several jobs at once (finding a claim, finding its object, and deciding whether a qualifier like a conditional or negation governs it), every bug fix tends to move one boundary of that pass and expose the next. Repeated review findings of the form 'X leaked into Y' or 'the qualifier was too far / too close' are usually the same unanswered question: where does one unit end and the next begin.

How to apply:
1. Name the unit explicitly before writing any matcher: sentence, clause, or claim. Write it down in the code as a function or type, not as an implicit character window.
2. Segment first, then analyze. Split input into units with a dedicated step (clause boundaries such as conjunctions, commas before a new subject, subordinate-clause markers), and run each detection only inside one unit. Do not let a fixed-width window (e.g. 'N characters or end of sentence') stand in for a linguistic boundary.
3. Separate the jobs. Use distinct steps for: locating the subject/verb, extracting the object, and checking scope of qualifiers. Each step reads only its own captured span, never the whole match.
4. Scope qualifiers to the unit they govern. A conditional or negation applies only to the clause it introduces or immediately precedes, not to anything later in the sentence.
5. When review rounds keep finding boundary bugs, stop patching the pattern. Treat it as a design defect: step back and restate the unit of analysis.

Testing:
- Include inputs with multiple units per sentence where each unit independently triggers the detector (e.g. two first-person action clauses joined by a comma or 'and').
- Include cases where a qualifier precedes one clause but not the next, and vice versa.
- Verify that a new test actually exercises the failure path: if the bug is one unit swallowing the next, both units must contain the triggering element, or the test passes vacuously.
- Assert on per-unit results (which clause was detected, what object was extracted), not just on an overall yes/no.
