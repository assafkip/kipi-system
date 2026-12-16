---
id: a-small-change-runs-its-owning-tests-not-the-sweep
kind: pattern
title: A small change runs the tests that own it, never the full sweep
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

Per issue: the required check plus one mutant per new decision point, each against the one test file that should kill it. No main gate suite and no neighbour sweeps; at most one neighbour file, only when it calls the changed function by name and the change alters its contract. CI runs the full suite once per PR.

Trap: the capability gate with no flag IS the full sweep (every in-scope test artifact). Its registration question is answered by --check-only. The same holds for a bare pytest over a directory and an unscoped verify run.

Review is sized to the change: a one-line fix gets one standard reviewer.
