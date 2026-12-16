---
id: enumerate-every-route-into-a-state-before-guarding-it-and-te
kind: methodology
title: Enumerate every route into a state before guarding it, and test each route
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a bug shows up as an undesirable state (for example, an empty result, a null value, or an unexpected refusal), resist the urge to add a guard at the point where the symptom appears. A state can usually be reached by several distinct routes, and a guard written for the route you happened to observe will often mislabel or mishandle the others. Each later review then finds another route, adds another patch, and the fix never converges. Repeated patches to the same symptom are a sign that one piece of reasoning is missing: nobody has defined the single authoritative list of ways the system can reach that state.

How to apply:
1. Before writing code, list every distinct route into the state. Ask what different inputs, modes, or preconditions could each produce it. Treat routes as separate if they have different causes, even when they look the same downstream. Do not merge two routes into one because their output matches.
2. Turn the list into a table with these columns: route, how to detect it, correct outcome, and the message shown to the user. Some routes should fail or refuse. Others should fall back or continue. Write both kinds down explicitly.
3. Implement against the table instead of against the observed symptom. Make sure each route is distinguishable in code, so that the outcome and the message match the actual cause.
4. Derive the tests from the table, not from the fix. Include at least one test per row. Cover the negative cases as well: the routes that must NOT trigger the new behavior, such as a path that must fall back instead of refusing. A test that only asserts the new guard fires can pass while a neighboring route is broken.
5. When a reviewer finds a new route, add it to the table first. Then update the code and the tests. Do not patch the code alone.

Signal to watch for: if a second or third review round reports a wrong outcome or a misleading message for the same symptom, stop patching. Build or repair the route table before changing any more code.
