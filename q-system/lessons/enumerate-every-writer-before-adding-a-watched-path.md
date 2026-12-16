---
id: enumerate-every-writer-before-adding-a-watched-path
kind: methodology
title: Enumerate every writer before adding a watched path
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you add a path to an integrity or tamper-detection watch set, you create an implicit contract: every legitimate process that writes to that path must have a sanctioned way to do so. Examples include re-registering a hash, updating a baseline, or going through an approved install step. Otherwise those writes are reported as tampering. If you add the path before mapping its writers, review turns into a slow drip. Each round finds one more unsanctioned writer, and the change runs out of review budget.

How to apply:
1. Before adding a watched path, list every code path that can create, modify, or replace it. Search for direct writes, copies, syncs, installers, and initialization or arming routines. Include the less obvious ones:
   - re-running setup on a system that is already set up
   - manual or administrative registration commands
   - reviewed or vendored install steps
   - update or sync loops whose source may lag behind or differ from the canonical template
2. For each writer, decide whether it is sanctioned. If it is, make sure it registers or refreshes the baseline as part of the write. If it is not, it should be blocked or flagged. Record this writer-to-sanction table in the change description so reviewers can check it all at once instead of discovering writers one at a time.
3. Write tests against the effective watch set, not a single configuration list. If some watched paths are computed at runtime (for example, derived from environment variables or the user's home directory) rather than declared in a static list, a test that iterates the static list cannot see them. Build the test's input from the same resolver the guard uses. Then assert that every resolved watched path is registered by every sanctioned producer.
4. Treat a second round of review finding "another writer" as a signal to stop patching one case at a time. Go back to step 1 and enumerate exhaustively.
5. Keep a checklist entry for this class of bug so future watch-set additions trigger the writer inventory automatically.
