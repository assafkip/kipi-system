---
id: cumulative-revision-notes-live-in-a-working-file
kind: pattern
title: Cumulative revision notes live in a working file, not in chat
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

When a piece of writing goes through more than two or three rounds of feedback, each round given as one note plus "rewrite" starts fresh and silently drops what an earlier round already won. Nothing checks round 4 against round 2.

Rule: past two rounds, keep a working file that every round opens first. It holds every reviewer note verbatim in a table with a status column (HOLDS / OPEN), treated as cumulative: a later note never cancels an earlier one unless the reviewer says so. Add a non-negotiables section, an earned-material section (lines that must not be dropped without a logged reason) and an append-only decision log (what changed, which note it served, the score if measured).

How to apply: each round becomes an edit against the open note plus a check against the standing table, never a regeneration from the source idea. "Remember the notes" is not durable across a long session; a file read at the start of every round is.
