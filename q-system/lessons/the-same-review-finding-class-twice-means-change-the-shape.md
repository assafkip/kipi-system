---
id: the-same-review-finding-class-twice-means-change-the-shape
kind: pattern
title: The same review finding class twice means change the fix shape, not patch a third time
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

Two consecutive review rounds whose findings share a class (same file, same mechanism, a different region) mean the fix shape is wrong. The next action is a structural change, or parking the PR with the class captured once; never a third denylist patch.

How to apply: set the round cap before dispatch and put it in the brief. A round called final is final: on anything but approve, stop and report. Do not push nit fixes after an approve with nits; a new head costs a full round.
