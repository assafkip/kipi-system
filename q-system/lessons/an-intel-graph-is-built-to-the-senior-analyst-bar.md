---
id: an-intel-graph-is-built-to-the-senior-analyst-bar
kind: pattern
title: An intel graph or dashboard is built to the senior OSINT analyst bar
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

For any analyst-facing graph, dashboard or tool, design as a senior threat-intel analyst would use it: ship what to do next, not what is in the data. The checklist: typed edges, confidence on every edge, cluster hulls, threat scoring to node size, per-entity pivot links, noise roles filtered by default, a diff view per ingest, export to STIX, MISP or CSV, search first. No image thumbnails as graph nodes; images are evidence attached to claims.

What fails: dashboards with no actions, dot-soup graphs, untyped edges, single-mention noise.
