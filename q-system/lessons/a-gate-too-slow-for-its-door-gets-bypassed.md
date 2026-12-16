---
id: a-gate-too-slow-for-its-door-gets-bypassed
kind: pattern
title: A gate too slow for its door gets bypassed
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A gate's runtime is part of its design. A ten-minute pre-commit is a hook people run --no-verify around, which is the same protection as no hook. "It should not run all the tests for every change" is a defect report about the door, not a request to weaken coverage.

How to apply:
- Scope the fast door by ownership: the staged test itself, tests naming the staged module, tests naming a data file's basename. Keep the full run at the slow doors (pre-push, CI) so nothing reaches main untested.
- Never let a narrowed selection come back empty and pass. Empty takes a declared fallback; an undeclared fallback means the full suite.
- Time the fixed overhead on its own before blaming the suite (one interpreter per file was half the cost once).
- Prune at collection, not by passing explicit file arguments: explicit arguments bypass conftest collect_ignore.
- Selectors reading `git diff --cached --name-only` want --no-renames, or the old module name vanishes and its tests are skipped.
