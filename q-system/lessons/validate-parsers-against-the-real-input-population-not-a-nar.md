---
id: validate-parsers-against-the-real-input-population-not-a-nar
kind: methodology
title: Validate parsers against the real input population, not a narrow fixture
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When code depends on an undocumented format (an implicit contract), do not infer the grammar from the one example in front of you. A captured fixture that holds only a single shape of entry will let every test pass on an overly narrow parser, while the real data holds variants you never saw. Each review round then exposes one more shape, and the fix-and-resubmit loop stalls.

How to avoid it:
1. Before writing the parser, survey the actual target data. Enumerate the distinct entry shapes present, such as single-line entries, multi-line entries, continuations, nested items, blank separators, and unusual delimiters. Count them across the whole input, not a sample.
2. Write the inferred grammar down explicitly, even informally, so reviewers can check it against reality instead of rediscovering gaps one at a time.
3. Build fixtures that cover every observed shape. Include edge cases deliberately rather than copying whatever slice happened to be convenient.
4. Add a test or check that runs the parser over the real, full input and flags any entry it cannot classify. Unmatched entries should fail loudly, not be silently skipped.
5. Be clear about what your measurement measured. A passing test suite tells you about the fixture, not the target. Confirm that the instrument (the fixture or sample) is representative of the population before trusting its verdict.
6. If a reviewer finds a new shape, do not patch just that case. Re-survey the full input for all remaining shapes before resubmitting.

Principle: test against the population of shapes the real data contains, not against your guess of what the data looks like.
