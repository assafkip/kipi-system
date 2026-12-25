---
id: prove-seam-claims-in-specs-with-code-not-prose
kind: methodology
title: Prove seam claims in specs with code, not prose
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a design spec or review-driven fix describes how two or more existing code paths meet (which function writes which record with which fields, where in a call sequence a transformation happens, how one module's output feeds another, how two logs or data sources are joined), treat that claim as untested code. A prose claim about a seam is only true for the paths its author traced. Each reviewer traces a different path (a different caller, a different input, a different owner of the state), finds a case the prose does not cover, and the fix adds more prose that is again only true for the traced paths. This produces review loops in which each round finds new holes in the text the previous round added.

How to recognize it: classify each review fix by kind. One-place fixes (a single check, a list entry, a return value, a test name, a wording change) are true or false on their own and rarely cause later findings, even when they add new mechanism. Seam fixes, whose truth depends on control flow across more than one function or module, are the ones that spawn follow-up findings. The dividing line is not whether a fix adds mechanism. It is whether the claim's correctness depends on several code paths agreeing.

What to do:
1. While writing or revising a spec, tag every seam claim explicitly.
2. For each seam claim, either replace the prose with an executable check (a test or fixture that drives every relevant path through the seam), or point to existing code or tests that already prove it. A test runs every path its fixture builds. A review round only checks the paths one reviewer happens to trace, and each round is slow.
3. If a seam cannot be proven cheaply, consider removing it from scope or deferring it to separate work instead of patching it in prose again.
4. Track review findings by the fix that caused them. If findings keep coming from seam fixes, stop iterating on the text and switch to proof by code.
5. Keep applying ordinary one-place fixes in prose. They converge.

The point: prose describing cross-path wiring can only be checked by more review, which converges slowly and runs into review-round limits. Turn seam claims into tests early, and keep prose for claims that are true in one place.
