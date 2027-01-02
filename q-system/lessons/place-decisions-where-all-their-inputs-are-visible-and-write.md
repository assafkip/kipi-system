---
id: place-decisions-where-all-their-inputs-are-visible-and-write
kind: pattern
title: Place decisions where all their inputs are visible, and write tests that can fail
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two recurring failure modes let a defect pass multiple reviews:

1. A decision is made in a component that lacks the facts the decision depends on.
- Symptom: a rule like "the newest item wins" is inherently comparative, but a guard that qualifies it (e.g., "ignore routine or boilerplate items") lives in a stage that only ever sees one item at a time. The comparing stage never receives the information the guard used, so the two drift apart and edge cases slip through.
- A related form: classifying an input's origin or type by inspecting its content instead of looking it up from an authoritative registry or metadata. Guessing from content is the same mistake, a decision made without the real facts.
- How to apply:
  - For each rule, list the facts it needs. Put the rule in the one place where all of those facts are present at once, usually the stage that sees every candidate together.
  - Keep per-item stages to extraction and normalization. Have them pass the attributes downstream (flags, kinds, timestamps) instead of filtering on a judgment that needs context.
  - Resolve identity and type from structured metadata or an explicit lookup table, not from heuristics over text. Fail loudly when the lookup misses.
  - In review, ask: "Does the code making this decision actually have every input the decision depends on?"

2. The test for a rule cannot fail.
- Symptom: the test fixture happens to satisfy the rule for an unrelated reason. In the example above, the "newer item" also carries a second property the guard already allows through, so the test passes whether or not the rule works.
- How to apply:
  - Build fixtures that differ from the baseline in exactly one dimension: the one the rule is about.
  - Do mutation-style checks. Temporarily break or remove the rule and confirm the test goes red. If it stays green, the test is not testing the rule.
  - Add negative and failure-path cases, such as an upstream component failing, returning nothing, or returning partial data. Push those cases through the full pipeline end to end, not just the unit.
  - Cover the boundary forms the guard treats differently, so each branch of the guard is exercised on its own.

Why it matters: multiple approvals give no protection when reviewers check each stage locally and the tests are green by construction. Moving decisions to where their facts live, and requiring tests to prove they can fail, closes both gaps.
