---
id: diagnose-scheduled-job-failures-from-integrity-guard-refusal
kind: methodology
title: Diagnose scheduled-job failures from integrity-guard refusals before retrying
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a scheduled background job starts exiting non-zero, don't assume a network or auth problem, and don't retry until you know the cause.

1. Find the real job definition. Ask the scheduler which definition it actually loaded, instead of trusting the repository copy. Record the command it runs and where its error output goes.

2. Read the last line of the error log first. A deliberate refusal message from a startup guard, such as 'configuration changed since deploy', points to state drift, not a transient fault. Retrying will not fix it and may hide it.

3. Check pinned or fingerprinted manifests for stale entries. Deploy-time integrity checks often keep a manifest of hashes or pins for every managed unit. When a component is retired, its entry can stay behind in the manifest. The guard then fails for every job, including jobs unrelated to the retired component.

4. Fix the state through the normal deploy or render step that rewrites the manifest, not by editing it by hand or turning off the guard. Then confirm the manifest matches the full current set of managed units.

5. Verify in two ways:
   (a) Call the guard's check function directly and confirm it reports no problem.
   (b) Confirm a real scheduled run exits 0.
   Keep the failing log line and the passing evidence together.

6. Close with 'no source change required' when the defect was local runtime state. Then add a follow-up so that retiring a component also removes its manifest entry.
