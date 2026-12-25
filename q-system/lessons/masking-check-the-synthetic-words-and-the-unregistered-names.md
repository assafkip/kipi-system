---
id: masking-check-the-synthetic-words-and-the-unregistered-names
kind: pattern
title: When masking names, check the synthetic words and the names the registry never stored
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Replacing real names with synthetic ones has traps a hash-keyed replacement does not show you.

1. Synthetic words can themselves be registry terms, so the after-scan goes red because of the fix. Assert the synthetic token set has no overlap with the term set before writing anything.
2. The registry is not the full list of names. Find names outside it without printing them: mask once, then hash every capitalised token that is neither a dictionary word nor a token in the repo's code.
3. The sweep's own output leaks: pytest FAILED lines, grep lines and lowercase names. Pipe every summary through the masker plus a hash of any non-dictionary token.
4. A name pinned by a functional literal stays only inside test strings; test names and comments get the synthetic value.
5. Email regex classes can include an apostrophe and eat an opening quote.
6. Context lies about the class; check the repo's own allowlists before calling a term real.
7. Keeping a long term exposes a shorter one inside it; keep every real term inside a kept value, and find the minimal keep set against the file's own tests.

How to apply: report "names outside the registry" as its own count, and replace by tokens (string, comment, name) so identifiers and slugs keep valid shapes.
