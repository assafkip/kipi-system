---
id: a-tool-radar-scores-adopt-and-extract
kind: pattern
title: A tool radar scores two axes: adopt the tool, and extract its idea
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

When scoring a new tool against the stack, ask two questions: should we use it (adopt: act now, worth a look, skip) and is a piece of it worth building into our own system (extract: mine or none, with what and where). A skip-adopt plus mine-extract is often the best row.

How to apply: the scoring step is a script with a deterministic guard, not a session habit. A mined finding's target names exactly one build kind (skill, rule, hook, schema, agent or script), whole word, or it fails closed to none; a ledger keyed by normalized URL means a scored tool never re-surfaces. The daily job is off under the fleet stop switch until it is re-wired.
