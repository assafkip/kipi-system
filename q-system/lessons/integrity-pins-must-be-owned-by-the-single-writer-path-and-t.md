---
id: integrity-pins-must-be-owned-by-the-single-writer-path-and-t
kind: pattern
title: Integrity pins must be owned by the single writer path, and the guard needs a sanctioned repair route
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Failure shape: a tamper or drift guard keeps a second record of some managed artifact set, such as content hashes of service or config definitions. It refuses to start anything when the live set differs from the recorded set. The record stays true only by convention: every code path that writes, removes or renames an artifact is supposed to also call the record updater. Over time this breaks in two ways. First, call sites multiply. Each new change, for example retiring a component, adds another explicit 'update the record' call. Writers outside the main installer never make that call at all: cleanup routines that unlink files, manual renames to a 'retired' suffix, and unknown actors. One missed writer is enough for the guard to block everything. Second, the repair path is itself behind the guard. The deploy or self-heal routine runs the guard before acting, sees drift, stops, and alerts a human. It never re-records or reconciles the artifact set, because it does not own those artifacts. Even the watchdog is guarded. Once drift happens, nothing automated can clear it. The guard also cannot tell an authorized change from tampering, so stale artifacts can also linger when their owner is removed.

How to prevent it:
1. Give the artifact set exactly one authority. Route every create, update, remove and retire through one function or command that changes the artifacts and updates the record in the same step. Remove the scattered per-call-site record updates. A new retirement should be data, such as a declarative list of desired artifacts, not a new script with its own record call.
2. Make the record derived, not parallel, where you can. Compute the expected set from the declarative source of truth, and have the authority reconcile live state to it: install what is missing, prune what is extra, then record.
3. Give the guard a sanctioned repair route. The deploy or reconcile path should be the one actor allowed to act on drift. It reconciles from the source of truth and re-records, instead of refusing and paging a human. Keep the strict refusal for paths that are not authorized.
4. Make authorized changes distinguishable from tampering. Examples: a signed or committed manifest of the intended set, a change journal written by the authority, or a reconcile that checks live state against the declared intent rather than only against the last snapshot.
5. Find stray writers. Search for every operation that touches the artifact directory (unlink, rename, move, write) outside the authority, and either route it through the authority or delete it. Add a check, in tests or lint, that flags direct writes to that location.
6. Watch for the smell. If the history shows one more 'update the record' call added for each feature or retirement, you have N patches standing in for one missing authority. Fix the ownership, not the latest call site.
7. Test the recovery scenario. Introduce drift on purpose: a manual rename, a deleted artifact, a removed component. Assert that the automated path returns the system to a startable, correctly recorded state without a human.
