---
id: enumerate-all-readers-of-a-shared-record-before-changing-its
kind: methodology
title: Enumerate all readers of a shared record before changing its format or semantics
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you change a shared artifact that several components consume (a status record, verdict file, state blob, config entry, or message schema), list every reader before writing the change, not after review finds them one at a time. A change made with only the obvious consumer in mind tends to pass review in rounds: each round surfaces the next reader that breaks, and the iteration budget runs out before the fix converges.

How to do it:
1. Before editing, search for every place the artifact is read, parsed, hashed, compared, or gated on. Include scripts, schedulers, retry and redrive tooling, merge or bypass gates, repair jobs, and anything that checksums or fingerprints the content. Readers that hash or diff the artifact break even on changes that look harmless, such as reordering fields or adding a line.
2. Write the reader list down in the change description. For each reader, note which part of the artifact it depends on: position, exact text, a checksum, specific fields, or ordering.
3. Classify each reader as unaffected, needing an update, or needing a compatibility shim. Update or shim all affected readers in the same change.
4. Add a check, or at least a test case per reader, so that a future format change fails loudly instead of being caught by a reviewer.
5. Ask reviewers to check the completeness of the reader list itself, not only the diff.

Heuristic: if a fix sits at a chokepoint, its blast radius is the set of everything downstream of that chokepoint. If you have a personal checklist rule for this situation, run it as an explicit step before coding. Knowing the rule does not help unless it is triggered at the start.

Signal that you skipped this step: consecutive review rounds that each find a new consumer of the same artifact. When that happens, stop patching one reader at a time, do the full enumeration, and fix everything in one pass.
