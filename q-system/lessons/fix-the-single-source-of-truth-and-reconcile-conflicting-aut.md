---
id: fix-the-single-source-of-truth-and-reconcile-conflicting-aut
kind: methodology
title: Fix the single source of truth, and reconcile conflicting automated gates
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two failure patterns often compound to exhaust a bounded review cycle (e.g., a fixed cap on review rounds) without reaching a clear verdict.

1. Conflicting implicit contracts between automated checks. When two automated actors share a workflow, each may enforce a rule the other doesn't know about. Example: a reviewer is required to include runnable code samples, while a style or content filter in the same pipeline flags unlabelled blocks as unwanted prose. Each is correct under its own rules, but together they create a hidden tax: every flagged output must be regenerated, and regeneration can silently overwrite or drop the most important content (such as the findings or the verdict itself).
How to apply:
- Inventory every gate, filter, or validator that touches an agent's or tool's output, and write down what each requires and rejects.
- Look for pairs where one actor's required output matches another's rejection criteria. Resolve the overlap explicitly with a shared labelling convention, an exemption keyed on unambiguous markers, or a documented precedence rule.
- Make critical output (verdicts, findings) structurally protected so regeneration cannot replace it. Validate that it is present before the round counts as complete.
- Treat "verdict missing" as a pipeline defect to investigate, not a reviewer error.

2. Patching symptoms instead of the single authority. When each fix creates a new regression, such as a false positive becoming a false negative, or an exemption broader than the case it targets, the fixes are probably being applied at the edges rather than at the one definition that governs the concept.
How to apply:
- After any fix that triggers a regression, stop and ask: which single definition (pattern, schema, predicate) is the authority for this concept? Are other places re-deriving or special-casing it?
- Fix the concept once, at that authority. Keep related checks co-located with it instead of scattering exemptions downstream.
- Prefer widening or correcting the canonical definition over adding narrow carve-outs. Each carve-out is a new place for drift.
- Add test cases for both directions, cases that must match and cases that must not, so a fix cannot trade one error class for the other.
- With a limited number of review rounds, do this root-cause step in the first round. Spending early rounds on narrow patches leaves the real fix for the last round, with no room to verify it.
