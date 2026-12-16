---
id: check-sibling-columns-before-adding-or-overwriting-a-field
kind: pattern
title: Check sibling columns before adding or overwriting a field
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

When two sources disagree on a field and the options look like "correct it once, leave it, or add a new column", first compare the other source against every sibling column the human already keeps. Once, most of the disagreeing rows already carried the other source's value in a neighbouring column the operator filled by hand, and most of the rest were a known lag. Overwriting would have erased the original value; a new column would have been a third copy.

How to apply: measure the disagreeing rows against neighbouring human-maintained columns (dates, status, invoice) in the same read, and bucket the residue (blank, lag, conflict) before choosing. "Likely reading, not verified per row" in a ticket is the cue.
