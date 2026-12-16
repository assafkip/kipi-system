---
id: collapse-duplicate-approvals-when-output-targets-share-ident
kind: pattern
title: Collapse duplicate approvals when output targets share identical rules
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a review or approval gate is applied per output target (channel, destination, environment), check whether several targets are governed by the exact same set of rules. If they are, key the approval to the rule set rather than to each target: one approved artifact satisfies every target that shares those identical checks.

How to apply:
1. Group targets by the full set of validation rules they enforce, not by target name.
2. For each group whose rules are byte-for-byte identical, require a single approval and let it fan out to all members.
3. Make the grouping derived, not hand-maintained: compute it from the rule definitions so it updates automatically when rules change.
4. The moment any target gains a distinct rule (e.g. a length limit, format constraint, or extra prohibited term), split it out of the group and require a separate check for that difference. Ideally only the delta is re-checked, not the whole artifact.

Why: per-target approvals over identical rules add no extra safety, only extra round-trips, and approvals that are time-limited tend to expire unused while waiting for the redundant second sign-off.

Limit: this is only valid while the rule sets are genuinely identical. Treat any divergence, however small, as breaking the equivalence.
