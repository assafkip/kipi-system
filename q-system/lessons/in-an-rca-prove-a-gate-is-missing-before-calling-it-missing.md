---
id: in-an-rca-prove-a-gate-is-missing-before-calling-it-missing
kind: pattern
title: In an RCA, prove a gate is missing before calling it missing
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_g.py
---

A root-cause analysis that says "no gate exists for this" is usually wrong in a mature system. The common failure is a gate that exists but is scoped wrong (it walks some directories and not the one the defect shipped from), unwired for this content (the writer is gated but this body is emitted unconditionally), informational only (it fires and routes to review instead of blocking), or stranded on a branch that never reached main.

How to apply, for each defect in the RCA:
1. Grep the codebase for the gate, advisor or check that should have caught it.
2. Check the run output: did it run at all on this artifact?
3. Check whether it fired on the defect.
4. Check whether it blocks or only reports.
Only after all four checks is missing a valid conclusion. The fix is usually wire it, widen its scope or promote it to blocking, not build a new one.
