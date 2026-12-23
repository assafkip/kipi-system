---
id: enumerate-every-route-into-a-state-before-guarding-it
kind: methodology
title: Enumerate every route into a state before guarding it
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When one condition (for example, an empty result, a missing value, or a no-op input) can be reached by several distinct paths, fixing it with a guard at the place where the symptom shows up tends to handle only the path you happened to observe. Each later review then finds another path that hits the same guard and gets the wrong outcome. This shows up as a chain of small patches to the same spot, which signals that a single model of the condition is missing.

How to apply:
1. Before writing the fix, list every route that can produce the condition. Ask what upstream inputs, modes, or shortcuts lead there: the full computation, an incremental or delta computation, a precondition that is already met, a cached or skipped step, and so on. Keep routes separate even if they look alike, because two routes that seem to be one often need different outcomes.
2. Write a small table with columns for the route, how to detect it, and the correct outcome (refuse, fall back, proceed, or report a specific message). Do this before touching code, and get it reviewed if possible.
3. Implement the fix so it dispatches on the route explicitly instead of on the shared symptom.
4. Derive the tests from the table, with at least one case per row. Include the rows where the correct behavior is NOT the new guard, such as a fallback or pass-through that must keep working. A test written only from the fix checks the case you just added (for example, that it refuses). It does not check the neighboring route that must not refuse, so it can pass while that route stays broken.
5. If a review finds a new route, add it to the table first, then to the code and tests.

Heuristic: when you are about to make a second or third patch to the same condition, stop and build the route table. Repeated patches usually mean one missing authoritative decision point, not several independent bugs.
