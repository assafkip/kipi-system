---
id: carry-the-approved-artifact-through-every-stage-instead-of-r
kind: pattern
title: Carry the Approved Artifact Through Every Stage Instead of Re-Deriving It
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: A human approves a concrete plan (e.g., a list of items to change, with targets for each), and the implicit contract is that exactly what was approved is what executes. Reviews then verify this contract at only one checkpoint per round: first that an approval list exists, later that its wording is right. Nobody traces an approved row all the way to the action that actually runs. Meanwhile each downstream stage independently recomputes the target (a rename destination, a path, an ID) from its own inputs, so the executed result can silently diverge from the approved one even though every individual check passes.

How to apply:
1. Name the contract explicitly: write down that the approved artifact is the single source of truth for execution, and identify which fields in it are binding (targets, destinations, identifiers).
2. Make the approved artifact the input, not a reference. Downstream stages must consume the approved values verbatim (pass the record itself, or a stable key into it) rather than re-deriving them from the same raw inputs with their own logic.
3. Eliminate parallel derivations. Search for every place that computes the same target. If more than one exists, collapse them into one function whose output is what gets approved, then thread that output forward.
4. Verify end-to-end, not at one point. Write a test that takes a sample approved row and asserts the executed action uses the identical target, across every hop (plan -> approval -> transform -> execution). Checking presence or wording of the approval list alone is insufficient.
5. Add a runtime guard: immediately before executing, compare the action's target to the approved value and abort on mismatch, logging both.
6. In review, require a trace: for at least one approved item, the reviewer follows it from approval to the final side effect and confirms nothing recomputed it along the way.

Signal you need this: multiple review rounds each fixing a different point in the same flow, or any pipeline where a human-approved value and an executed value are produced by separate code.
