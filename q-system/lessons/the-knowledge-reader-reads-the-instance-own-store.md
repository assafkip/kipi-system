---
id: the-knowledge-reader-reads-the-instance-own-store
kind: pattern
title: The knowledge reader reads the instance's own store, never the skeleton
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

knowledge-inject.py calls knowledge_supply.py, which reads the instance's OWN q-dir through knowledge-sources.json and injects verbatim excerpts with path:line, a status label and a coverage line. It never reads the skeleton repo. A case name the founder types scopes the search, and the header says how many other stores were not searched.

Settled, do not re-propose: prompt-level target scoping (removed after three review rounds). A target narrows only its own items to its declaring cases, never the prompt.
