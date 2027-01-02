---
id: name-the-source-of-truth-for-duplicated-data-before-patching
kind: pattern
title: Name the Source of Truth for Duplicated Data Before Patching Review Findings
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: the same review rule fails round after round. Each round fixes the exact example in the finding, and the next review finds a new input the fix doesn't handle. When this happens, stop patching examples and look for an implicit contract.

Typical cause: one fact lives in two places, such as free-form input text and a structured field derived from it. Nothing in the code says which is authoritative or how one is produced from the other. Often an upstream component (a model, a parser, an external service) does the derivation, and downstream code only sees its result. Contributors then add local heuristics next to the existing reader to reconcile the two copies. Each heuristic covers only the formats its author thought of.

How to resolve:
1. List every place the fact is stored or inferred. Write down which component produces each copy.
2. Choose one authoritative source. Usually that is the structured value from the component that already understands the full input space.
3. Make the contract explicit in code: a type, an interface comment, a validation step, or a single accessor that all consumers must use.
4. Delete ad-hoc re-derivations that duplicate the upstream component's job. If downstream code must check consistency, have it compare against the authoritative value instead of re-parsing raw input.
5. Test the contract against a representative range of input formats, not just the one cited in the review.

Review heuristic: if a fix is shaped like 'also handle format X', ask whether this code should be interpreting format X at all. When two review rounds hit the same rule, escalate to a root-cause pass on the data contract before writing another patch.
