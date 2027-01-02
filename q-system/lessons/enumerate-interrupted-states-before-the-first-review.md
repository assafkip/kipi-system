---
id: enumerate-interrupted-states-before-the-first-review
kind: methodology
title: Enumerate interrupted states before the first review
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change introduces a multi-step operation that mutates shared state (creating, populating, staging, publishing, cleaning up), design it against a failure model rather than the happy path. Before the first push, write a short table listing every intermediate state the operation can be left in: after each step completes, and when the process is killed between any two steps. For each state, record what the next run will see, what a concurrent worker will see, and which component owns detecting and recovering it (resume, roll back, or reap). Gaps in that table usually point directly at the design you need, such as building in a private staging location and publishing atomically, plus a reaper for orphaned partial artifacts. If you skip this step, reviewers end up discovering the states one at a time, and each fix tends to expose the next unhandled state. That is how a change exhausts its review rounds.

When one engineer writes a design brief that another implements, organize the brief around states rather than around review rounds. Name every state and the expected behavior for each, including orphaned or abandoned leftovers. Do not hand over a primitive or command as the solution to a step until you have checked its actual behavior against the constraint it is meant to satisfy. For example, confirm whether a move or rename refuses when the destination exists or silently nests inside it. An unverified claim in a brief becomes a defect the implementer has to find and fix, and it costs a review round.

Checklist: (1) list all intermediate and killed-between-steps states; (2) assign an owner and recovery action to each; (3) cover concurrent actors and leftovers from earlier crashed runs; (4) verify the real semantics of every primitive the design depends on before putting it in a brief; (5) treat any state a reviewer finds as a sign the table was incomplete, and re-derive the table instead of patching that one case.
