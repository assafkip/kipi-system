---
id: test-each-fix-against-the-whole-contract-not-just-the-bug-it
kind: methodology
title: Test Each Fix Against the Whole Contract, Not Just the Bug It Targets
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change goes through several review rounds, each round's fix can quietly break something the previous version handled correctly. The usual cause is that every fix gets validated only against the specific failure it was written to address. Three habits prevent this.

1. Test the neighbors of a fix, not just its target.
A fix aimed at one case usually changes how a shared mechanism behaves, such as an allow list, an override, a filter, or a merge step. The test that proves the fix often uses the very input the fix was designed to refuse. That proves nothing about every other input that goes through the same mechanism.
- Before you merge a fix, list every behavior that touches the code path you changed.
- For each one, add at least one test case that is not the reported one, including cases that should still pass through.
- If a contract is tested only at the library level, it is not tested where your new composition uses it. Add a test that goes through the real entry point (the top-level API, gate, or pipeline) using inputs that exercise the new composition.
- Any new combination of existing components that a change introduces needs its own test, even if each component is already well tested.

2. Surface implicit contracts before reusing a function in a new way.
Reusing a helper on a hand-built subset of data assumes it only works on what you give it. Many helpers do more than one job, for example:
- they add global or document-wide results;
- they apply filters or exceptions at the end;
- they have side effects that repeat when you call them twice.

Before you call a function in a new pattern, read what it actually returns and the order in which it applies rules. If the name or docstring does not state those duties, fix the documentation, or split the function into single-purpose parts. Then add a test that fails if a second call duplicates or drops results.

3. Fix the class of input, not the reported examples.
For pattern-matching logic (regexes, heuristics, classifiers), adjusting the logic to each reviewer's single counterexample swings it between too narrow and too wide. Each round passes the newly reported string and fails some untested one.
- When the first defect is reported, build a small corpus that includes positive cases, negative cases, and boundary cases such as different word orders, clause positions, window lengths, and near-miss phrasings.
- Run every revision against the whole corpus and report the pass/fail table, not one example.
- Keep the corpus as a regression test so the next change can't reopen old gaps.
- If the same root cause shows up in a later retrospective, treat it as a process gap. Make corpus-based validation a checklist item rather than relying on memory.

Quick review checklist for any multi-round fix:
- What shared mechanism did this round's change touch?
- Which other inputs go through it, and is each one tested?
- Is there a test through the real entry point for any new composition?
- Does a reused helper do anything beyond what the call site assumes?
- Was pattern logic checked against a corpus or a single string?
