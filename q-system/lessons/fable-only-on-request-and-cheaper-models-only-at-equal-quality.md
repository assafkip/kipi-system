---
id: fable-only-on-request-and-cheaper-models-only-at-equal-quality
kind: pattern
title: Fable only on request; a cheaper model only when it matches quality
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

Do not spend the most expensive model tier by default. Build subagents get an explicit model, never an inherited one, and Fable runs only when the founder asks for it. Bot runtime pins stay where they are unless a cheaper model is shown to fail the job; never raise a pin to be safe.

Superseded in part on 2026-11-13: a cheaper model is never chosen on price alone. No job class moves off Opus until a same-ticket, both-models test shows the cheaper one is no worse on every quality line.
