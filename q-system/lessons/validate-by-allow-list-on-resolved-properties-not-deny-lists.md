---
id: validate-by-allow-list-on-resolved-properties-not-deny-lists
kind: pattern
title: Validate by allow list on resolved properties, not deny lists of spellings
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a check must reject unsafe or out-of-scope inputs (paths, expressions, references, code snippets), do not write it as a list of forbidden spellings. Spelling-based deny lists invite whack-a-mole: each review round finds one more equivalent form (a home-directory shorthand, an alternate API reaching the same capability, an indirect lookup through a registry or module table), you patch that one spelling, and the next round finds another. If the same bypass shape appears more than once, stop patching and redesign.

How to apply:
1. State the real invariant as a property of the resolved value, not of its text. For example: 'the fully resolved, canonicalized path lies inside the project root', not 'the path does not start with ~'.
2. Check that property after normalization: expand, resolve symlinks and relative segments, then compare against the allowed boundary.
3. For inputs that can express arbitrary behavior, such as embedded code or expressions, invert the rule into an allow list. Permit only a small, explicit grammar (for example, plain data references under one known namespace with literal values) and reject everything else by default. Do not try to enumerate dangerous functions, because there are always more ways to reach the same capability.
4. Write tests for the property itself, with a few representative bypass forms, so a new spelling fails closed instead of passing.
5. In review, treat a second finding of the same type as a signal of a design flaw, not as another bug to patch. Escalate to a rule redesign before spending more review rounds.

Rule of thumb: if your validation reads 'reject X, Y, Z', ask whether it could read 'accept only A' or 'accept only if the resolved value satisfies P'. The second form usually converges in one round. The first form rarely converges.
