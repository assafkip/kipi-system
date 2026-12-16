---
id: close-the-gaps-that-strand-approved-work-and-break-long-live
kind: methodology
title: Close the gaps that strand approved work and break long-lived branches
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Three failure modes tend to occur together when a change stays open across many review rounds and drifts behind the mainline. Each needs its own fix.

1. Every review outcome needs a named consumer.
An 'approve with minor follow-ups' verdict is not a terminal state. It hands work to someone. If the automated worker that would act on it has already used up its attempts, nobody takes the follow-ups. Approved work then sits unmerged, or is closed without being merged. Make sure that:
- Each verdict type (approve, approve-with-nits, request-changes) maps to an explicit next actor or job, and that actor exists after automated retries are exhausted.
- Monitoring that finds stalled work does not look only at open items. A change closed without merging, while its tracking ticket is still unresolved, is a stall and should be surfaced, not treated as history.
- Iteration caps are enforced by escalating to a human, not by letting the item go quiet.

2. A merge gate should judge what the commit introduced, not every artifact it touches.
A check that asks 'is this artifact valid?' over the whole tree will fail on artifacts that entered the mainline through a path that skipped local hooks, such as a hosted merge. Every later 'merge mainline into my branch' then fails for content the branch author never wrote. To avoid this:
- Scope pre-commit and pre-merge checks to the diff, meaning files added or modified by this commit relative to its parent, and not the full tree.
- Run the same validation server-side, so nothing reaches the mainline unchecked and no backlog of invalid artifacts builds up.
- When you add a gate, measure how many existing artifacts already violate it. Fix or grandfather them before enforcing.

3. Globally unique identifiers allocated on branches need a reservation mechanism.
If IDs are minted by convention (for example, date plus a letter suffix) independently on parallel branches, two branches can claim the same ID. Nothing notices until they meet in a merged tree. Options:
- Reserve IDs centrally before use, through a registry, a counter service, or a claim committed to the mainline first.
- Or use collision-resistant IDs, such as ones that include a branch, author, or random component.
- Keep a binding or uniqueness test that runs on the merged result, because it is the backstop that catches collisions. Renumber on the losing branch and update every reference.

General takeaway: for any long-running change, ask who acts next after each possible state, whether gates judge only the change's own contribution, and whether any shared namespace can be written concurrently without coordination.
