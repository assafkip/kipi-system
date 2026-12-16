---
id: run-the-check-before-stating-a-mechanism-or-a-status
kind: pattern
title: Run the check before stating a mechanism or a status word
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Three times in one session the same shape: assert, then verify. Rejections were called "correct" before the client brief was read. A comment said "filed for the skeleton" when nothing was filed. A high-priority ticket claimed a collector pre-filter dropped two candidate types after reading one regex line; a second regex twenty lines below named all four types, and one call to the real filter function disproved the ticket.

Rule: before stating a mechanism ("X happens because Y"), run the thing. Before writing a status word (filed, wired, verified, done), do the action. Past tense in a document is a claim, not an intention.

How to apply: reading one line of a regex is not reading the filter; read the whole rule or drive the real function. A false high-priority mechanism in the tracker is worse than silence. When a claim turns out wrong, record the correction in place rather than editing it away quietly.
