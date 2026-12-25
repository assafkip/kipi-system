---
id: scope-review-findings-on-pre-existing-behaviour-and-test-the
kind: methodology
title: Scope review findings on pre-existing behaviour, and test the invariant directly
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: when a fix exists to make two input forms behave identically (e.g. an escaped and an unescaped variant of the same thing), review churn often comes from two mistakes: folding a finding that is really about behaviour the change never owned, and never writing a test for the one invariant the change exists to establish.

1. Before folding any review finding, check whether the behaviour it describes already existed on the base branch. Reproduce the case against the base, ideally in a small verification table (case, base result, after-fix result). If the base already behaves that way for the original form, the finding is about pre-existing semantics, not about your change.

2. For a finding about pre-existing behaviour, make a scope decision; don't patch inside the current change. Ask: is there a fold that stays inside this change's definition of done? If changing the original path alters behaviour the change didn't own, and changing only the new path breaks the parity the change promised, then there is no valid in-scope fold. Acknowledge that the finding is valid. Then file it as a separate follow-up, and keep the current change unchanged.

3. Treat "new mechanism introduced during review" as a red flag. A fold that adds a new class of logic (a new parser, a new regex for a non-trivial grammar, a new state machine) during review tends to bring its own edge cases. Each fix to those edge cases invites another round, which is how a review hits its round cap. Folds that touch one place and reuse existing mechanisms usually converge in one more round. If a fold needs new mechanism, it probably belongs in its own change.

4. Give the change's core invariant its own test. Listing cases one form at a time (form A gives X, form B gives X) doesn't enforce the relation between them. Write a test that takes each body in a shared corpus, derives its twin (e.g. the escaped version), and asserts both get the same result. This test should:
   - fail on the base branch, so it serves as the red-first test for the change;
   - pass after the fix;
   - run in CI on every later commit, including review-fold commits.
   Then any fold that silently breaks parity fails CI before a reviewer has to catch it by reading.

5. During RCA, trace where later findings land. If most findings after round one hit code written by a single early fold, the root cause is that fold's scoping, not the reviewers' thoroughness.

Checklist per finding: (a) does it reproduce on the base? (b) does any fold exist that honours the definition of done? (c) does the fold add new mechanism? (d) does the invariant test still pass? If (a) is yes and (b) is no, defer it. If (c) is yes, strongly consider deferring it.
