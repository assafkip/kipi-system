---
id: a-reorg-rewriter-never-touches-evidence-paths
kind: pattern
title: A reorganization rewriter never touches evidence, data or output paths
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

A persona or repo reorganization that rewrites paths runs a rewriter over many files. The rewriter never touches evidence, data or output paths: forensic case evidence and its outputs are records, and a path rewrite there changes what the record says. The reorg itself is reversible through its manifest (--rollback) for as long as the manifest exists.

Context: the 2026-07 GTM consolidation moved one instance's product tree into the GTM persona and renamed the instance; that persona's original product later stopped and its GTM agent was repurposed.
