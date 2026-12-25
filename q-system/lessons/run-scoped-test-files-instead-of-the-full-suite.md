---
id: run-scoped-test-files-instead-of-the-full-suite
kind: pattern
title: Running the full suite instead of the 52 scoped files cost 40 minutes versus 23 sec...
date: 2026-12-23
held_by: q-system/.q-system/tests/test_ticket_route.py
---

Per issue, run the required check and the one test file that owns the changed behavior, with one mutant per new decision point. The full suite belongs to CI once per PR, never to the build loop. A full-suite run measured about 40 minutes; the 52 scoped files took 23 seconds.

How to apply:
- Put the fixed budget at the build door, before the ticket prompt, so every run gets it without relying on memory.
- Name test files, never a directory or a bare test runner.
- Hold the door with a test that fails when the budget text is removed or the scoped-file rule is weakened.