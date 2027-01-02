---
id: shared-registries-carry-implicit-contracts-audit-every-reade
kind: methodology
title: Shared registries carry implicit contracts: audit every reader and always write through the single writer
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a shared data file or registry is consumed by several independent readers, each reader may interpret it with a different implicit contract. Adding rows that look harmless from the writer's point of view can silently change behavior elsewhere. A common example: a list that one subsystem treats as records with a lifecycle stage, while other subsystems treat every row as fully qualified regardless of stage.

How to avoid this:

1. Before adding new kinds of rows to a shared registry, enumerate every reader. Search for all code that loads or parses it, not just the module you are working in. For each reader, write down what it assumes a row means and whether it filters on status or stage.

2. Look for a filter that one reader already applies and others lack. If one consumer restricts to a subset of stages and the others don't, that inconsistency is a latent bug. Decide whether each reader should apply the same filter. Centralize the filter as a shared helper so readers cannot drift apart.

3. Treat security- and policy-sensitive readers as high risk. These include anything that gates what may be published, redacted, or exposed. An unfiltered row there can widen or narrow a gate unexpectedly. Add a test that inserts a row at each non-qualifying stage and asserts the gate is unaffected.

4. Make the contract explicit at the write side. Document the semantics in the writer or schema, for example: 'every row here is treated as X by readers A, B, C'. Alternatively, have the writer warn or refuse when a row would have cross-cutting effects.

5. Never hand-edit a registry that has a designated single writer or transactional API. Write through that API even for bulk or one-off merges. The writer enforces normalization such as key ordering, defaulted fields, and derived values. Bypassing it produces drift that reviewers will flag, and it costs extra review rounds.

6. For bulk imports, do a dry run through the writer. Diff the result, then run the readers' tests against the staged data before opening the change for review.

Rule of thumb: the meaning of a shared file is defined by all of its readers, not by its writer. Audit the readers before changing the data, and let the canonical writer produce the bytes.
