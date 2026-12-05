---
id: when-patches-keep-missing-fix-the-scan-not-the-predicate
kind: methodology
title: When Patches Keep Missing, Fix the Scan, Not the Predicate
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a filter or detector gets an exemption rule, review finds a counterexample, the rule is patched, review finds another, and this repeats for several rounds. Each patch handles exactly the example it was shown, and the class of failures stays open.

How to diagnose and fix it:

1. Separate the two parts of the detector. Most detectors have a traversal (which units get grouped and examined together: tokens, pairs, windows, runs) and a predicate (how a grouped unit is judged). Before patching, ask which part the bug lives in. If an exemption that applies to one group can hide a neighbouring element from inspection, the defect is in the traversal. Non-overlapping windows are a classic case: exempting one window means the next element is never paired with anything. Changing the predicate cannot close a traversal defect. List every exemption that uses the same traversal (sentence-position rules, allowlists, category rules) and probe each one with a crafted input. If they share the hole, you have confirmed the root cause.

2. State the input class before writing the fix. Write one sentence describing the property the fix must guarantee for all inputs, not for the reported example. For example: every element not on an allowlist is judged together with each of its relevant neighbours, wherever it sits in the sequence. Design the fix to satisfy that sentence. If you cannot write the sentence, you do not yet understand the bug. Without it, review becomes your test generator: one finding, one patch, one new example, repeated.

3. Replace rules; don't stack them. When a new case appears, check whether the new rule subsumes the old one. Keeping both side by side creates interactions nobody designed. Prefer one general mechanism over a pile of special cases.

4. Test the property, at the right level.
 - Write property-style or table-driven tests that vary position, run length, and which neighbour carries the exemption, rather than pinning only the reported example.
 - Include at least one end-to-end test through the public entry point. Unit tests on an internal helper can pass while the integrated path ignores that helper.
 - Mutation check: stub out or disable the feature and confirm some test fails. If nothing fails, nothing protects the feature.
 - Confirm that test actually runs in CI. Tests marked local-only, slow, or environment-dependent and excluded by the CI selector provide no protection there.

5. Measure cost on every round. Rule-on-rule patching often brings hidden quadratic behaviour: re-slicing per gap, re-entering a walk for every pair, or rescanning the whole prefix on each call. Add a performance test with a realistically large input and a time budget, and precompute positional facts in a single pass instead of searching on demand.

Heuristic: if the same feature needs a third patch for a new example of the same kind, stop patching. Re-derive the input class, check the traversal, and rewrite against a property test.
