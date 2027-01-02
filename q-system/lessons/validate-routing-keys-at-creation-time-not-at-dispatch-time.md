---
id: validate-routing-keys-at-creation-time-not-at-dispatch-time
kind: methodology
title: Validate routing keys at creation time, not at dispatch time
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: when work items are routed to executors by a metadata field (e.g., a project/category label) rather than by the content that describes where the work actually belongs, any mismatch between the two silently wastes an execution cycle. The router is usually correct by its own definition; the defect lives upstream in whatever step creates or files the item.

How to apply:
1. Identify the single predicate the router actually uses. Read the code that is really running (deployed/installed copy), not a repo copy that may have drifted. Write the predicate down explicitly, e.g. 'item.routing_field == executor.registered_name'.
2. Identify the authority that predicate reads (registry, config map, environment fallback chain). Note the fallback order, since a later fallback can quietly change ownership.
3. Separately identify every place the item carries a *descriptive* claim about where it belongs (a target-location line in its spec, the origin it was cut from, the reporter's context). These are often what humans believe drives routing, but frequently are ignored by the router.
4. Before writing an RCA, correct any misattribution: if a finding says 'the router overrode field X with field Y', verify the router reads either field at all. Misdiagnosing the mechanism leads to fixing the wrong component.
5. Tabulate each affected item: routing field value, actual intended destination, and whether the router behaved correctly. If the router was correct, move the fix to the creation/promotion step.
6. At the creation step, make the implicit contract explicit: require the destination as an input (no default inferred from where the tool was invoked), resolve it against the same authority the router uses, and reject or warn when the descriptive target and the routing field disagree.
7. Add a cheap pre-dispatch guard that re-checks consistency (descriptive target resolves to the same executor as the routing field) and refuses to spend an execution slot on a mismatch.

Key heuristic: if a tool assumes 'the place I was run from is the place the work belongs', that assumption is an implicit contract; either pass it explicitly or validate it before anything expensive happens.
