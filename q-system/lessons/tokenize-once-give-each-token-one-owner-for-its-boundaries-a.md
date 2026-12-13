---
id: tokenize-once-give-each-token-one-owner-for-its-boundaries-a
kind: pattern
title: Tokenize once: give each token one owner for its boundaries and properties
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When several independent scanners (regexes, loops, helper parsers) read the same text to extract the same kind of token, each one silently decides where a token starts and ends and what surrounds it. Any property of the token (e.g. 'is this a date', 'is this a count') that is implemented as a filter on just one scanner's output stays invisible to the others. Bug fixes then land in whichever scanner a review happened to hit, and the same defect resurfaces through a different path in the next round.

How to apply:

1. Single tokenization pass. Extract each token kind exactly once, in one place, into a small structured record: its normalized value, its exact surface text and span, its neighboring context, and its derived classifications. All downstream checks consume these records instead of re-scanning the raw text. If several patterns are genuinely needed, merge them into one scanner that emits the one record type.

2. Put properties on the token, not on a pipeline stage. Classifications like 'is a year/date', 'is part of a range', 'is a possessive form' belong on the token record, computed once. Then every consumer sees them automatically and no stage can be blind to them.

3. Do not reuse a pattern across different questions without checking its contract. A pattern built to pull out values for lookup can afford loose boundaries (absorbing trailing punctuation or separators, because the value parser forgives them). The same pattern is wrong when the question concerns the token's literal surface: what it looks like, what is printed back, or what category its shape implies. When you reuse an extractor, write down what its boundaries guarantee. If the new use needs exact boundaries, trim to them explicitly or write a dedicated tokenizer. A cheap guard is to assert that the reported surface text round-trips to the value and contains no stray punctuation.

4. Test the input space, not the review's examples. Regression tests that only replay the sentences a reviewer quoted make the test suite, and so the fix, exactly as narrow as the last report. Build a matrix that crosses the forms a token can take (bare; followed by comma, period, colon or other punctuation; possessive; inside brackets or quotes; a pair; a range; written as a word versus digits; with separators) against each category it can belong to. Generate the cases programmatically so every cell runs. A fix should be expected to pass the whole matrix, not just the reported line.

5. Treat repeated rounds as a structural signal. If the same class of defect returns after two patches, stop patching instances. Look for duplicated parsing paths or an implicit contract being stretched past its design, and consolidate.

Checklist for reviews: How many places read this text for this token kind? Where is each derived property computed, and can every consumer see it? Is any reused pattern being asked a question it was not built for? Does the test set enumerate forms × categories, or only past bug reports?
