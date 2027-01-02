---
id: enforce-output-integrity-contracts-at-every-entry-point-and-
kind: methodology
title: Enforce output-integrity contracts at every entry point, and account for every unit of work
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a pipeline has several entry points (e.g., on-demand, scheduled, batch) that share a generate -> transform -> verify -> publish flow, an ordering bug fixed in one entry point often survives in the others. Treat the fix as a contract, not a patch.

1. State the invariant explicitly: "the exact bytes an entry point emits are the bytes its final verification judged." Any step that can mutate output (editors, rewriters, sanitizers, reader/policy gates) must run before the last verify, on every pass including retries and revisions.

2. Hold the invariant in one place. Move the ordering into a shared function or pipeline stage that every entry point must call, rather than re-implementing the order per entry point. If entry points must stay separate, add a structural check (an assertion, or a lint/test that enumerates all entry points) so a new or old path cannot skip it.

3. When fixing an ordering bug, search for every other path that composes the same steps and fix or delete the duplicates in the same change. Record in the fix which entry points were audited.

4. Test each entry point, not just the one where the bug surfaced. Parametrize contract tests over all entry points, and include the adversarial case: a mutating step that actually changes the output (e.g., an editor that revises), not just a pass-through stub. A test that only drives the convenient path proves nothing about the scheduled or batch path.

5. Make per-unit outcomes observable. For any job that must produce N units, write one record per unit with its identity (slot, channel, item) and its status: filled, or unfilled plus a machine-readable reason (which gate rejected it and why). Do not let a unit failure collapse into a generic run-level error.

6. Add a reconciliation check that a script can run: filled + unfilled == due, for every run. Alert when the equation fails or when the unfilled rate spikes, and group failures by reason so a systematic cause (like a mis-ordered verify) shows up as a cluster rather than as scattered losses.

Outcome: ordering contracts cannot drift between entry points, tests catch regressions on every path, and partial losses are explained per unit instead of discovered by counting.
