---
id: measure-the-gap-before-engineering-the-fix
kind: methodology
title: Measure the Gap Before Engineering the Fix
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a task is to close a data gap (for example, changes that may have landed between a copy step and a cutover), measure the size of the gap before building anything to close it. A prose claim like 'the migration is idempotent, just re-run it' sets an assumption, not a requirement. If the definition of done allows a cheap branch ('either ship the reconciliation tool, OR show the gap was checked and is empty'), take the cheap branch first: run a query, record the count, and stop if it is zero. Building correct concurrency or merge logic for a window that held no data can use up several review rounds for nothing.

Before writing any multi-writer merge or reconciliation, confirm that a shared, explicit row identity exists. Every side must be able to read it from a contract, not infer it. If the real natural key (a title or name field, for instance) lives only inside each consumer's code and the storage layer offers only surrogate ids, treat the problem as hard by shape. Expect each review round to turn up one more source, key rule, or ordering rule the merge doesn't know about. At that point, either write down the identity contract first, or change the approach (freeze writes, a single writer, or prove the gap is empty) so you don't iterate on an unbounded merge.

When review asks for a remedy, review the remedy's own failure mode before shipping it. Every half of a paired control needs the same enforcement. If 'pause' is real code but 'resume' is only a doc note or a table cell telling an unattended process or operator what to do, the second half will fail silently. For each manual or deferred step, ask: what happens if nobody does it, and what alarm fires? If the answer is 'nothing', automate the step, add a check or alert that detects it was missed, or remove the need for it.

Checklist before starting gap-closing or migration-reconciliation work:
1. Quantify the gap with a real measurement and record the result.
2. If the definition of done offers a cheaper verification path, take it when the data supports it.
3. Confirm a shared identity contract exists that every writer can read.
4. For each remedy, list how it fails and make sure each part has enforcement or an alarm, not just documentation.
