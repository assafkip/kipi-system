---
id: a-brain-file-stating-live-state-goes-stale
kind: pattern
title: A brain file that states live state goes stale; verdicts come from the artifact
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

A 2026-08 fleet audit traced "the model gets it wrong three times" to instruction files (CLAUDE.md, AGENTS.md) that state live-state facts (rates, client lists, jobs called live) which went stale. A doc's claim about running state is a hypothesis until checked against the live artifact: launchctl, the log, the registry.

How to apply: keep live state out of instruction files (point at the record that holds it), and audit with read-only checks of the live artifact, never with doc claims.
