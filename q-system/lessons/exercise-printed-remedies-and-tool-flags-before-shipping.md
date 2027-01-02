---
id: exercise-printed-remedies-and-tool-flags-before-shipping
kind: methodology
title: Exercise Printed Remedies and Tool Flags Before Shipping
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a check, gate, or error message tells the user how to fix or bypass a failure (for example, a waive/override command, a config snippet, or a retry instruction), treat that printed remedy as code that must be tested. Before submitting, actually run the suggested command against the failing case and confirm the gate then passes. Remedies written from memory often reference the wrong key, file, or identifier the consumer actually uses, so they look correct in review but fail in practice.

Apply the same discipline to tool flags and options whose behavior you are relying on for correctness, especially around edge cases (e.g., how a version-control listing flag treats files that are ignored but were explicitly tracked anyway). Do not assume a flag covers the edge case; construct that exact case and observe the output.

General rule: before writing a fix, either read the producer of the data you depend on (to learn the real keys and semantics) or run the consumer end-to-end on the specific scenario in question. Do this before requesting review, not after reviewers find the gap. This prevents late fixes pushed after final review and avoids exhausting limited review rounds on issues a single local run would have caught.

Practical checklist:
1. For every user-facing remedy your code prints, reproduce the failure, execute the remedy verbatim, and verify success.
2. For every flag or option central to the change, build a minimal fixture covering the edge case and confirm the behavior.
3. Identify which identifier the consumer keys on (file, field, unit) by reading its source rather than inferring it.
4. Record the verification in the change description so reviewers can see it was exercised.
