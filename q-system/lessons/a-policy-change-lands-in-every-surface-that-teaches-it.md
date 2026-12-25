---
id: a-policy-change-lands-in-every-surface-that-teaches-it
kind: pattern
title: A policy change lands in every surface that teaches it
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_g.py
---

When code starts enforcing a new policy, every prompt, reviewer instruction, docstring, README section and contract test that still describes the old policy becomes a silent contract violation. The code works, the prose still reads fine, the tests pass, and the model keeps following the old contract. The drift shows up later as a rate change in real runs: deadlocks, a spike in gate findings, cleanup scrubbers firing.

How to apply:
1. Inventory every surface that describes the policy. Grep for the old policy wording verbatim: prompts, reviewer prompts, docstrings, tests, trackers.
2. Update every surface that describes the policy in the same PR. "Code now, prompts later" is the drift window.
3. Add a contract test that fails if the old wording comes back, so the next edit cannot reopen the drift.
4. Record in the PR body which surfaces changed and what failure the drift would have caused.
