---
id: validate-routing-keys-at-creation-time-not-at-dispatch
kind: methodology
title: Validate routing keys at creation time, not at dispatch
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a work item is routed to an executor by a single metadata field (e.g. a project or queue label), the router is only as correct as whatever step populated that field. A common failure: an upstream 'promote' or 'file' step assumes the item's routing key equals the repository or component where the fix actually belongs, and nothing verifies that assumption before an expensive dispatch is spent. The router then does exactly what it was written to do and sends the work to the wrong place.

How to diagnose:
1. Before blaming the router, read the code that actually runs, not a stale copy in a working tree. Deployed copies can diverge substantially from the source checkout; confirm which file the scheduler executes and measure against that.
2. Reduce the routing decision to its literal predicate (e.g. 'item.project == this executor's registered name'). Write it down. Many suspected routing bugs evaporate once the real predicate is stated; often the router ignores fields people believe it honors (such as a free-text target line in the item body).
3. Identify the single source of truth the predicate compares against (a registry, config map) and tabulate each affected item: routing key, where it originated, where the fix belongs, and whether the router's outcome was correct by its own rule.
4. If the router is correct by its own rule, the defect is upstream: find the step that assigns the routing key and check whether it derives the key from the fix's true target or merely inherits it from the context it was invoked in.

How to fix:
- Make the creation/promotion step derive the routing key explicitly from the declared target (e.g. a required target-repo argument mapped through the same registry the router uses), rather than defaulting to the caller's context.
- Add a pre-dispatch guard: if the item declares a target in its body/definition-of-ready that disagrees with its routing key, refuse to file or dispatch and surface the mismatch.
- Keep one authority for name-to-location mapping and have both the filer and the router read it, so they cannot drift.
- Correct any written findings that misdescribe the router's behavior, so future investigators do not chase a non-existent override.

General principle: when a field is an implicit contract between two components, validate it at the point it is written, using the same authority the consumer uses, before any costly action depends on it.
