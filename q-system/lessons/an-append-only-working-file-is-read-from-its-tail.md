---
id: an-append-only-working-file-is-read-from-its-tail
kind: pattern
title: An append-only working file is read from its tail
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_g.py
---

A long working file kept append-only and newest-last never edits a passage when it becomes wrong; a later decision-log entry corrects it. So its body is full of superseded passages, and any line in the middle is a claim that was true when written. One session made three wrong assertions this way: it quoted mid-file passages (a fork "still open", a segment "still in", a lane "not built") that later entries had already resolved.

How to apply:
- Read the last decision-log entries before quoting anything from the middle. Roughly the last fifteen.
- Before you call something open, missing or undecided, search the tail for the resolution.
- When a memory or a note about the file disagrees with the file's tail, the tail wins, and the memory gets corrected.
