---
id: mutation-test-the-detector-not-only-the-code
kind: pattern
title: Mutation-test the detector, not only the code
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A lint, fixture or stub that never fires reads exactly like one that works, and every run confirms it. Three instruments failed this way in one session: a lint whose match was too loose (an argument read as an invocation), a stub whose passthrough glob disabled it, and a fixture that aborted before the branch under test while the assertion accepted any ERROR line.

How to apply:
- Before trusting a new detector, run it over the corpus and name the true positive you expect. Zero findings on a corpus you know contains one is a broken detector.
- Mutate the fix out and require the detector to flag it, then restore and require clean.
- For a stub, assert it fired. Key it on a unique property of the call.
- Never let an assertion accept a class of failure when the test is about one failure; require the exact message.
- Strip comments before text matching.
- Every alternative in a detector's pattern must name something that runs (a call, an invocation), never a declaration, a constant name or an import. Disable the use, leave the declaration, and the detector must go red.
