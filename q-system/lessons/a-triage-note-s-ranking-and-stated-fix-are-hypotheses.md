---
id: a-triage-note-s-ranking-and-stated-fix-are-hypotheses
kind: pattern
title: A triage note's ranking and stated fix are hypotheses
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A backlog note's observation usually survives. Its ranking and its stated fix usually do not. Re-measure both against the real source before building, even when you wrote the note an hour ago: a self-authored note reads as verified and gets less scrutiny, which is backwards. The same holds for an analysis skill's output: good file pointers, unreliable severity.

How to apply:
- Reproduce the person-facing output, not the described symptom. "Refuses silently" and "receipts a refusal as an acceptance" are the same class and different fixes.
- When a note names a raise, grep for the raise. Notes describe the layer they can see, not the layer that decides.
- When two copies of a vocabulary disagree, count the producers of each before picking which side to fix.
- A green suite around a stale vocabulary often means the fixture manufactures the input.
- A site that comes back clean gets written as a passing test, not assumed.
- Capture fixtures from the interface the code actually calls; a wrapper can return a normalized view that differs from the endpoint underneath.
