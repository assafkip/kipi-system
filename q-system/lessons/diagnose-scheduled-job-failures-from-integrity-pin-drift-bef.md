---
id: diagnose-scheduled-job-failures-from-integrity-pin-drift-bef
kind: methodology
title: Diagnose scheduled-job failures from integrity-pin drift before changing code
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a scheduled background job starts failing with a nonzero exit, check whether a runtime integrity guard is refusing to run before assuming a code bug. Some deployment setups pin hashes or snapshots of service definitions (for example, scheduler config files) at deploy time and refuse execution if anything has drifted since. A common trigger is retiring a component: its definition file is removed or changed, but the pin manifest still references the old state, so every guarded job fails even though its own logic is fine.

How to approach it:
1. Read the job's stderr log first. A guard refusal usually names the exact drifted artifact, and that artifact is often unrelated to the failing job.
2. Match the drifted artifact to recent change history, such as decommissions, renames, or manual edits made outside the deploy process.
3. Prefer fixing the cause through the normal deploy path: remove the retired artifact and regenerate the pin manifest. Do not hand-edit pins or weaken the guard.
4. Before writing any code, check whether a later deploy has already resolved the drift. Often no source change is needed.
5. Verify with layered evidence: force-restart the job through the scheduler, confirm the last exit code is 0, confirm the run counter has increased, and run the same health predicate your monitoring uses so you know the consumer agrees it is clean.
6. When invoking scheduler or service-manager commands, pass literal, fully resolved targets rather than shell-expanded ones. Safety layers may reject expansions, and literal targets are easier to audit. In programmatic consumers, build argument lists and resolve identifiers such as the user ID through the language runtime instead of a shell.
7. Keep the scope tight. If the cause was deploy-state drift, leave unrelated health checks, retry policies, and other jobs unchanged, and record the red and green evidence so the monitoring owner can close the issue.
