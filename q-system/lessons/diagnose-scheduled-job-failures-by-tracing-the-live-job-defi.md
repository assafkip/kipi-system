---
id: diagnose-scheduled-job-failures-by-tracing-the-live-job-defi
kind: methodology
title: Diagnose scheduled-job failures by tracing the live job definition and checking runtime integrity pins before blaming the environment
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a scheduled background job starts failing with a non-zero exit, don't assume a network, credential, or flaky-environment cause, and don't paper over it with retries. Work through it like this:

1. Find the definition that is actually loaded. Ask the scheduler which definition file and command it is running, rather than trusting what you think the repo deploys. Then confirm whether your codebase manages that job at all. Search for its identifier. A job installed and rendered by a different project or installer is outside your repo's scope, and a fix may need no source change in your repo.

2. Read the job's own error log. Get the stderr/log path from the live definition and pull the exact failure line and timestamp. A deliberate refusal message from a guard or precondition check is very different from a crash or a timeout.

3. Suspect integrity or pin mismatches. Many deploy systems record a manifest of hashes or pins for the files they install, and a runtime guard refuses to run if the live state has drifted. A common source of drift is a component that was retired or removed while its entry stayed in the manifest. Every job sharing that guard then fails, even jobs unrelated to the retired component. Compare the manifest against the files that actually exist and look for orphaned or stale entries.

4. Repair the state the right way. Re-run the proper deploy or pin-refresh step so the manifest is regenerated from the real installed set. Don't hand-edit around the guard or disable it. When you retire a component, include removing its manifest or pin entry in the retirement checklist.

5. Verify deterministically before declaring success. Call the guard's check function directly and confirm it reports no problems. Confirm the manifest entry count matches the installed definitions. Then trigger one real scheduled run and confirm a clean exit with an empty or clean error log. Record the failing evidence and the passing evidence side by side, and state explicitly that no retry was used as a workaround. That keeps the fix from looking like it passed by luck.

The principle is to separate "the environment failed" from "our own safety check correctly refused stale local state." The second kind is fixed by repairing the state, not by retrying.
