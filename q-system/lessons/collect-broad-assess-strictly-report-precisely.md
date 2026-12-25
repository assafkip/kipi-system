---
id: collect-broad-assess-strictly-report-precisely
kind: pattern
title: Collect broad, assess strictly, report precisely
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

In an investigation, rigor belongs at the assessment gate (is it really malicious, builder or analyzer, real product or synonym) and at the reporting gate (tier, boundary, label). It does not belong at the collection door, where its only effect is blindness to what does not already fit.

Why: precision gates get added one at a time at collection, each correct alone (a scope rule, a keyword-pairing rule, a classifier bucket), and together they turn an investigation into a repeated static sweep. Do not overcorrect into sloppiness either: the assessment gates exist because mislabelled findings shipped. The fix is placement, not removal.

How to apply:
- Keep a lead queue. Every finding can spawn a lead; a link between actors is a lead. A dead lead gets a recorded reason (blocked, out of scope, dead end, duplicate), never a silent deletion.
- A scope drop parks, it does not discard: keep the row with the thread that made it interesting so a later finding can revive it.
- A subject-term x access-term pairing rule at collection cannot see a venue that discusses the subject without naming it. Give generic references their own broad pass, assessed strictly after.
- In a connections deliverable, flag a link nobody has followed as a lead with its pull cost.
