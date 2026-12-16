---
id: re-measure-a-reviewer-s-claim-about-its-own-fix
kind: pattern
title: Re-measure a reviewer's claim about its own fix
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

An adversarial reviewer's finding usually ships an executed reproducer. Its proposed fix usually does not. Treat them as two evidence grades: the defect is measured, the remedy's cost is asserted. A review once said its guard excluded none of ten caught defects ("checked"); applied verbatim it excluded one and turned three tests red, because the reasoning was about a different position than the guard read.

How to apply:
- Apply a proposed fix, then re-run the same population the code claims a number over, before a commit message repeats the reviewer's claim.
- When a review's parenthetical says "checked" about a rate or count, re-derive that sentence first.
- A remedy that costs a recorded defect is not automatically wrong; narrow it and re-measure.
- Record the correction in the commit and PR body so the next round does not re-propose the naive version.
