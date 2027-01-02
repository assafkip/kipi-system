---
id: guard-shared-state-writes-with-one-re-read-invariant-and-put
kind: methodology
title: Guard shared-state writes with one re-read invariant, and put each alarm where its question is owned
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a tool writes into shared state that other actors can change without coordination (humans, background jobs, cleanup sweeps), adding one guard per writer or per kind of data you know about loses. Each fix closes one gap, and the next run finds another. Replace the pile of special cases with one invariant enforced at the point of write: take the lock, re-read every byte you are about to overwrite or delete, and require it to match exactly what the plan saw when it was computed. If anything differs, abort or replan instead of writing. This covers writers and data classes you have not thought of yet, because it checks the precondition itself rather than trying to list who might break it. Signs you need it: a fix-up loop that keeps hitting its retry or round limit, and each incident review naming a different writer or a different kind of path.

Second, put a check or alarm in the component that already owns the question it answers. Before adding a metric, state the question precisely. 'Are we missing upstream changes?' and 'Do we hold local work that has not landed?' are different questions, even if both look like 'how far apart are these two states'. If one component already decides the second question using the system's own classification, add the alarm there and reuse that classification. Bolting a raw count onto a neighbouring component that only knows the first question measures the wrong thing. It also creates a second, drifting definition of the same concept.

Checklist: (1) List every write to shared state and confirm each re-validates its preconditions under the lock against the plan's snapshot. (2) Treat repeated per-case guards as a sign that an invariant is missing. (3) For each new alarm, name the question it answers and the component that owns that question, and put the alarm there. (4) Reuse the owner's classification rather than inventing a proxy metric.
