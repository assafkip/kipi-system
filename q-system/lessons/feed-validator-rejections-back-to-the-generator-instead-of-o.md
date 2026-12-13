---
id: feed-validator-rejections-back-to-the-generator-instead-of-o
kind: pattern
title: Feed validator rejections back to the generator instead of only blocking
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a generative model's output passes through a validation gate (a checker that refuses outputs containing disallowed content such as invented facts, numbers, or claims), design the pipeline with a feedback path, not just a refusal path.

Why prompt tuning alone fails: Adding or rewording prompt rules lowers how often a model produces a disallowed pattern, but it cannot make that rate zero. If you respond to each failure by guessing at new wording and retesting against the same class of failure, the loop has no natural end. It only stops when you hit an iteration cap or give up. Repeated prompt-fix rounds aimed at the same failure type are a signal that the fix belongs in the pipeline's structure, not its wording.

Why hold-only gates are costly: A gate that can only block (hold the output, exit with an error) turns a single disallowed token into a total loss of that run's deliverable. Since some nonzero failure rate is unavoidable, a block-only design guarantees periodic lost outputs.

The pattern:
1. Make the validator report exactly what it rejected: the specific token, phrase, or claim, and the rule it broke.
2. On rejection, send that precise finding back to the generator as a targeted rewrite instruction (e.g. "Remove or replace X; it is not supported by the source"), keeping the rest of the output intact where possible.
3. Re-run the validator on the rewrite. Allow a small, bounded number of retries (often one is enough).
4. Only if the bounded retries still fail, fall back to the hold/refuse path.

Consistency check: If several outputs in a system pass through the same kind of gate, audit whether they all share the same reject-then-rewrite contract. A lane built later or separately often gets only the refusal half. That implicit contract should be made explicit and shared, ideally through one reusable regenerate-until-clean helper, so every gated output gets the same recovery behavior.

Key principle: The validator's rejection detail is usually the most precise signal in the whole system. Discarding it and retrying blind, or just blocking, wastes it. Route it back to the writer.
