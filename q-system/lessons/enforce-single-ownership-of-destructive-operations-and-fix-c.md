---
id: enforce-single-ownership-of-destructive-operations-and-fix-c
kind: methodology
title: Enforce single ownership of destructive operations, and fix coverage gaps instead of adding a second actor
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change introduces a second component that performs a destructive or stateful operation already owned by an existing component (deleting resources, cleaning up artifacts, releasing locks), treat it as a design defect, not a review nit.

Why it hurts: the original owner has accumulated safety rules through past incidents, such as checking for live users of the resource, holding a mutual-exclusion lock, avoiding stale-index traps, and failing closed when a precondition check errors. A new, parallel implementation starts with none of these. Reviewers then rediscover the missing rules one per round. A capped review process cannot converge on a design that duplicates a solved problem, because the number of missing rules exceeds the number of rounds.

How to apply:
1. Make ownership decisions enforceable, not just written down. When an architecture decision says 'only component X performs operation Y', add a mechanical guard. This can be a test, lint rule, or static check that fails when any other code path performs Y, for example by calling the delete primitive on that resource class outside the owner. A recorded decision with no check is an implicit contract, and implicit contracts get violated silently.
2. Before writing a new actor, ask why the existing owner did not handle the case. Usually the answer is a coverage gap: the owner's configuration, discovery roots, or matching rules miss some layouts or locations. Fix the gap in the owner and add a coverage test asserting that every known layout or location is reachable by it. Once the gap is closed, the proposed second actor usually has no remaining job, so drop it.
3. Order review by blast radius, not by ease of finding. In the first review pass, before looking at argument parsing, help text, or dry-run output, ask: what is the most destructive thing this diff can do, and does an existing component already own that behavior? Surface design-level duplication in round one, when it is cheap to reject.
4. Treat 'each round finds one new safety issue in the same area' as a signal to stop iterating and re-evaluate the design. Repeated piecemeal findings mean the code is re-deriving knowledge that already exists elsewhere. The fix is to reuse or extend the existing owner, not to patch the copy again.
5. Keep the owner's safety rules encoded as tests. Then extending the owner is safe by default, and any proposed alternative can be checked against the same rule list.
