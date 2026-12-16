---
id: a-zero-yield-run-check-every-filter-before-calling-the-source-dry
kind: pattern
title: A zero-yield run: check every filter before calling the source dry
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A zero-result run is not evidence that a source is exhausted. It is evidence that zero results reached the end. Once, the queries a handoff said were never run had in fact run and returned results that day, and a host-level dedupe discarded every one before the crawler saw it. The dedupe key was wrong in both directions at once: one accepted row blacklisted a whole host forever, while rejected URLs were never recorded and were re-crawled repeatedly.

How to apply:
- Instrument the funnel per stage before theorising; split any log bucket that merges two causes.
- Re-run the live query and classify the results through the production predicates (import them, do not paraphrase them), against a copy with no writes.
- Compute the counterfactual: fresh under the current key versus fresh under the corrected key.
- Test a staleness hypothesis separately against historical retrieval volume.
- Rank losses by whether the filter is blind or ordered: a blind filter cutting 30% is worse than a ranked one cutting 45%.
