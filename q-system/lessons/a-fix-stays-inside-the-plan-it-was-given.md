---
id: a-fix-stays-inside-the-plan-it-was-given
kind: pattern
title: A fix stays inside the plan it was given
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_g.py
---

Scope creep compounds. A single renderer fix became a scope cut on a forbidden string, broken downstream tests, a fixture change, more broken tests, a builder-level gate and then a proposed week-long refactor. Each step added code paths and new problems, and the founder's verdict was that every big plan raised complexity and went out of scope.

How to apply:
- Execute the plan as given. When the plan creates friction, do not silently narrow or rewrite its boundaries.
- When a fix breaks downstream tests, stop and count the breakage before fixing the next layer up. Do not chain fixture fixes into new gates.
- Adjacent bugs found on the way: name adjacent bugs in one line and do not bundle them. Capture them for the fleet instead of widening this change.
- After the in-scope work is done, stop. No follow-up refactor pitch unless asked.
