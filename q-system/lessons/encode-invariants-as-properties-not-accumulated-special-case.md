---
id: encode-invariants-as-properties-not-accumulated-special-case
kind: methodology
title: Encode invariants as properties, not accumulated special cases
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a rule is really a single property, express it as that property. Do not grow a list of case-by-case exceptions.

1. Prefer property checks over denylists of another component's outputs. Suppose your code decides which messages, warnings, or transformations from another module are acceptable, and it does so by filtering them one at a time. Stop and ask what underlying property makes them acceptable. For example, a value that must be preserved exactly should bypass every transformation, rather than having each transformation's message whitelisted. A property written as N string filters will leak. Each review or bug report then adds one more filter, and the fix never converges. Write the rule once, at the level where it actually holds.

2. Do not let a measurement depend on a tokenizer you do not control. If a bound such as a length limit, word count, or complexity cap counts tokens produced by splitting on separators, that bound is only as strong as the separator assumption. Normalize first. Split on every plausible joiner (hyphens, underscores, dots, and so on) before counting. Otherwise a change in separators lets arbitrary content pass as a single unit. Keep in mind that an assumption like "one identifier equals one word" holds only for genuine identifiers, and adversarial or unexpected input will break it.

3. After removing behavior, re-run the hard cases, not just the nearby tests. When a fix deletes a check or transformation, that code may have been blocking some other bad input by accident. Running the tests for the feature you touched, plus the files that cover it, is not enough. Keep a small set of known-hard reproducers, including their variant forms such as different separators or encodings. Run all of them after every review-round change, especially changes that remove code.

Warning sign: if successive review rounds each add one more special case for the same concern, the design is wrong. Step back and find the single property before patching again.
