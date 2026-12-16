---
id: a-silent-input-window-hides-the-one-record-you-need
kind: pattern
title: A silent input window hides the one record you need
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

When an extraction or matching pipeline finds nothing for the exact record it exists to find, suspect the input window and the match granularity before the matcher. Both fail silently and leave counters healthy. One target hid behind three filters in turn: a head truncation (promises cluster at the end of a call, the part a head cut discards), a quote check that required a single physical line on hard-wrapped text (counted as a hallucination drop on text that was present), and a watermark that advanced past the unread tail.

How to apply:
- Before believing the source lacks it, print the target's offset against the window size and run the matcher on the target directly.
- When a drop counter increments, record what was dropped and why, not only the count.
- A cap that discards input must be reported in errors or must not bank its watermark.
- Raising a truncation constant moves the cliff; window with overlap instead, and size test fixtures past the old cliff so reverting the fix fails.
