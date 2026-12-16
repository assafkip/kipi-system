---
id: enumerate-interrupted-states-before-the-first-review
kind: methodology
title: Enumerate Interrupted States Before the First Review
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change introduces multi-step operations on shared or persistent resources (create, populate, stage, publish, clean up), design against a failure model, not just the happy path. Before the first push, write a table listing every intermediate state the operation can be left in: after each step completes but before the next, and after a kill or crash at any point. For each state, record (1) what the next run will observe, (2) what a concurrent worker will observe, and (3) which component owns detecting and resolving it (resume, roll back, or reap). Gaps in the 'owner' column point directly to missing mechanisms such as an atomic staging-then-publish step or a reaper for orphaned partial artifacts. Producing this table up front prevents the pattern where each review round fixes one failure surface and exposes the next, burning through review cycles.

When one engineer hands a design to another, organize the brief by state rather than by round of feedback: for each enumerated state, specify the expected handling and explicitly include the orphaned/abandoned case. Any primitive named in the brief as the mechanism for a critical step (e.g., a move, rename, or publish operation) must be verified empirically against its edge cases before it is handed over. Check whether it refuses or silently does something else when the destination already exists, whether it is atomic, and how it behaves when interrupted. An unverified assumption in a design brief propagates into the implementation and is typically discovered only by review or by the implementer measuring it.

Checklist: enumerate states including killed-mid-step; assign an owner per state; consider concurrent access; verify every named primitive's behavior on conflict and interruption; include orphan cleanup in the initial design.
