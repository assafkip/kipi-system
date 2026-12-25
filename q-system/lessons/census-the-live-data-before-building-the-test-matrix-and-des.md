---
id: census-the-live-data-before-building-the-test-matrix-and-des
kind: methodology
title: Census the Live Data Before Building the Test Matrix, and Design Cross-Cutting Rules Together
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: a change goes through several review rounds, and each round turns up a new gap. The gaps are not random. Each is a property of the real data the change must handle: a file type nobody listed, a size nobody expected, a way data enters the system that nobody modeled. The tests were built from the author's own list of cases, so each round tested a guess, not the target.

Lesson 1: Measure the real inventory before writing the test matrix.
- Before designing tests for code that runs over existing data, take a census of the actual production or live data. Record which file types or formats are present, the size distribution including outliers, and every path by which items arrive, move, or get fetched again.
- Build the test matrix from that census. Add your own enumerated categories only as a supplement.
- If a reviewer finds a gap, ask whether a census would have surfaced it. If so, re-run or widen the census instead of patching one case at a time. Patching case by case is circling, not converging.

Lesson 2: Scope each mechanism by what it actually costs, not by one shared allowlist.
- When a feature has several components, such as content-aware matching and raw-bytes matching, do not limit them all to the same type list for speed.
- Work out the real cost of each one. Cheap checks can apply to every item. For example, a size index built during an existing traversal, with an expensive hash computed only when sizes match.
- Restrict only the components that truly need type-specific handling, such as parsing or text normalization. Splitting scope this way closes whole classes of misses at once instead of one format per round.

Lesson 3: When you widen scope, redesign the rules that depend on it at the same time.
- Widening what a feature acts on often creates the need for a new rule. For example, once more categories of data are eligible for an action, you need a rule to tell an item's origin or direction apart.
- Design that rule together with the widening. Do not bolt it on afterward as a heuristic.
- Give such rules their own source of truth, such as an ingest or provenance record that captures where an item came from. Do not infer them from incidental signals like timestamps.
- Incidental signals break in ordinary cases. A legitimate re-fetch of an existing item looks 'newer' and gets misclassified.

Checklist before requesting review:
1. Has a census of the real data been taken, and is the test matrix derived from it?
2. Is each component scoped by its own cost, with no blanket allowlist?
3. Did any scope widening create new decisions, and does each one have an authoritative data source rather than a heuristic?
