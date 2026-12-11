---
id: stop-review-churn-remove-fragile-paths-allowlist-from-schema
kind: methodology
title: Stop Review Churn: Remove Fragile Paths, Allowlist From Schemas, Test on Real Data, Respect Data Ownership
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change goes through several review rounds and each round finds a new problem, the cause is usually structural, not a series of unrelated mistakes. Four recurring causes, and the fix for each:

1. Delete the fragile path instead of patching it (process).
Symptom: a hand-built safety step, such as a custom reader or validator added to make a risky path acceptable, gets patched each round, and every patch exposes a new edge case.
How to fix:
- After the second patch to the same component, ask whether the path needs to exist at all.
- Often the most robust fix is to make the risky operation refuse outright, with a clear error, and send callers to a safer supported path.
- Removing a capability ends the churn. Hardening it rarely does.

2. Derive allowlists from the schema you already have (code defect).
Symptom: a denylist blocks a few known-bad field names, while an authoritative schema already lists every field each operation accepts.
How to fix:
- A denylist misses unknown or newly added fields by design.
- Build a per-operation allowlist from the schema, preferably generated or checked against it.
- Reject anything not on the list. New fields are then blocked by default until someone explicitly allows them.

3. Build test fixtures from real data, not hand-typed examples (missing test).
Symptom: fixtures were written by hand, so they reflect the author's assumptions about the input.
How to fix:
- Before declaring a matching or normalization rule correct, run it over a sample of real production-shaped inputs, anonymized as needed.
- Measure misses against the simplest baseline, such as exact match, to confirm the new rule actually beats it.
- Turn every real-world miss into a permanent regression fixture.

4. Route data according to who owns it (implicit contract).
Symptom: some values in a record were authored by another party or inherited from context, for example a field carried over from an earlier message in a conversation. They get routed through a pipeline built for one party's own content, such as a personalization, style, or rewrite step.
How to fix:
- For each field, ask who authored it and what it is bound to.
- Inherited or third-party values should stay bound to their source context, unchanged, and should skip transformations meant for first-party content.
- Write this contract down explicitly in code or types so it cannot be silently violated.

General heuristic: if review keeps finding new instances of the same class of bug, stop fixing instances. Look for the missing structural guarantee (removal, allowlist, real-data test, or ownership boundary) that would make the whole class impossible.
