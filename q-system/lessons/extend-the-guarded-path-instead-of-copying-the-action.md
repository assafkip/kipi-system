---
id: extend-the-guarded-path-instead-of-copying-the-action
kind: pattern
title: Extend the Guarded Path Instead of Copying the Action
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a new requirement needs an existing side-effecting operation (a multi-step close, commit, publish, or state transition) to run in a new situation, do not build a second entry point or a second loop that re-implements the operation. The original path usually carries guards that were added one incident at a time: ordering of writes, return-code checks, concurrency or lock checks, skip conditions for in-flight work, and cleanup on partial failure. A copy keeps the action and drops those guards, and each one that is missing becomes a partial-failure state waiting to be found.

How to apply:
1. Before adding a new trigger for an existing action, find the single place where the action is performed and the loop or driver that guards it. List every guard it has and why each exists.
2. Implement the new behavior as a parameter, filter, or selection criterion on the existing guarded path, not as a parallel path. The goal (for example, run sooner, run on a subset, skip a wait) is usually a change to which items the existing path picks up, not a change to how it acts on them.
3. If review finds a defect in duplicated logic, stop patching the copy. Ask why the sequence exists twice, and collapse it back into one path. Repeated local fixes to a copy tend to move the failure around: each reorder or added check creates a new partial-failure state.
4. Review multi-write sequences as sequences, not line by line. For each step, ask what state the system is in if this step fails or the process dies right after it, and whether a rerun is safe from that state. Reviewers and authors should both do this walk.
5. Test at the boundary where side effects leave the process. Assertions on internal write helpers or ledgers are not enough. Also assert on the record of external calls (remote API, VCS, CLI invocations). Include tests that run the new trigger while conflicting live state exists, such as a lock or marker held by another worker or a run already in progress, so that missing guards show up as test failures.

Signal to watch for: a fix that takes several review rounds, where each round finds a new failure mode in the same block of logic. That usually means the logic is a partial duplicate of something already hardened elsewhere.
