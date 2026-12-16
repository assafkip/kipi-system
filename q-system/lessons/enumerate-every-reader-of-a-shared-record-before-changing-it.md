---
id: enumerate-every-reader-of-a-shared-record-before-changing-it
kind: methodology
title: Enumerate every reader of a shared record before changing its format
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you change the shape, location, or semantics of a shared record (a status file, verdict, marker, manifest, or any artifact consumed by multiple components), list every consumer of that record BEFORE writing the change, not after review surfaces them one at a time.

Why: shared records tend to accumulate readers quietly: gates, retry/redrive scripts, checksum or integrity checks, merge or bypass logic, convergence loops, re-arm/recovery jobs. Each reader may depend on a different property (the first line, a hash of the content, a field name, its presence or absence). If you fix only the reader you were thinking about, each review round discovers the next broken reader, and you burn review cycles serially instead of fixing everything in one pass.

How:
1. Before editing, search the whole codebase and automation (scripts, CI config, hooks, cron jobs, tooling in other languages) for every reference to the record's name, path pattern, and key fields.
2. For each reader, write down exactly what it depends on: existence, specific lines or fields, ordering, exact bytes (checksums/signatures), timestamps.
3. Classify each dependency as preserved, intentionally changed, or broken by your change. Fix or explicitly accept each broken one.
4. Put the reader inventory in the change description so reviewers can check it for completeness instead of finding readers themselves.
5. Add a test or assertion for each reader's contract where feasible, especially byte-sensitive ones like checksums.
6. If you already keep a personal checklist that says 'enumerate readers for chokepoint changes', make it a pre-implementation gate you actually run, not a lesson you remember after the fact.

Signal you skipped this step: successive review rounds each report a different consumer breaking on the same change.
