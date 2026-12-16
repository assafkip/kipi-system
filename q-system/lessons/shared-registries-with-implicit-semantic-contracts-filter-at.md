---
id: shared-registries-with-implicit-semantic-contracts-filter-at
kind: pattern
title: Shared registries with implicit semantic contracts: filter at the reader, write through the single writer
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When one data file is consumed by several independent readers, each reader may interpret it differently from how writers think of it. A common failure: a list of records that carries a lifecycle or status field (e.g. stages such as cold lead, prospect, active) is read by safety- or policy-critical code as a flat set of names, ignoring the status. Adding a record for an early-stage or speculative entity then silently changes downstream behavior, such as what may be published, redacted, or blocked, even though the writer only meant to track a lead.

How to prevent and detect it:
1. Before adding rows to a shared registry, enumerate every reader of that file (search for its loader functions and for any direct reads of its path). For each one, write down which fields it uses and which it ignores.
2. Look for an existing canonical filter elsewhere in the codebase, such as a constant set of statuses that count as 'real'. If some readers apply it and others don't, the inconsistency is the bug. Centralize the filter in one helper that every reader calls, rather than copying it into each reader.
3. Make the contract explicit at the write side. Add a docstring or schema note, plus a validation or warning in the writer, stating which readers consume the data and what a new row implies for each of them.
4. Add a test that inserts a non-qualifying-status record and asserts that policy-critical readers ignore it. Add a second test asserting that a qualifying record is honored.
5. Treat high-profile or sensitive entities, such as well-known organizations or anything tied to personal history, as review triggers whenever their presence in a list can change policy outcomes.

Process side: if a registry has a designated single writer (a transaction or helper that normalizes ordering, fills derived or default fields, and validates), never hand-edit or hand-merge the file, even for a bulk import. Generate the changes programmatically through that writer. Hand-built merges skip normalization such as key sorting and computed defaults. That produces avoidable review churn and can hide real semantic issues among cosmetic diffs.

Review checklist for any change to shared reference data: who reads this, do they all interpret the status field the same way, does this row alter any gate or policy decision, and was it written through the canonical writer?
