---
id: test-parsers-against-the-real-file-s-full-population-of-shap
kind: methodology
title: Test parsers against the real file's full population of shapes, not a narrow fixture
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a parser or merger targets a file whose format is an unwritten convention, the format exists only in the instances already in the file. A captured test fixture is a sample of those instances, and it can easily be a biased one, for example only the simplest single-line entries. Tests that pass against such a fixture show that the code handles the shapes the fixture contains. They say nothing about the shapes the real file contains. The failure mode looks like this: each fix generalizes from the one example in view, the tests stay green, and a reviewer who checks the real target keeps finding the next unhandled shape. That turns into repeated review rounds.

How to avoid it:
1. Before writing parsing or matching logic, inventory the target itself. Scan the whole real file, or a representative corpus, and list every structural variant of an entry. Look at single-line vs multi-line entries, nested or continued content, optional fields, unusual delimiters, and the first and last entries.
2. Write that grammar down explicitly, even as a short comment or doc. An implicit contract that only lives in examples will be guessed differently by each contributor.
3. Build fixtures from the inventory so that every discovered shape appears at least once. Treat a fixture that holds only one shape as a red flag.
4. Add a check that runs the logic over the full real file (or a fresh snapshot of it) and reports any entries that fail to parse or match. This measures the target, not just the sample.
5. When a review turns up a new shape, don't patch only that case. Re-run the inventory to see whether other unseen shapes exist, and widen the grammar and fixtures together.

General principle: a measurement only describes the thing it was taken on. Before you trust a passing result, confirm that the instrument, whether fixture, sample, or count, was pointed at the actual target population and not a convenient subset.
