---
id: bounded-automated-review-loops-kill-the-whole-process-tree-c
kind: pattern
title: Bounded automated review loops: kill the whole process tree, count only real verdicts, and keep incremental diffs across clean merges
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automation runs an expensive external tool (for example an AI reviewer or a long analysis job) inside a time bound and a round cap, four failure modes tend to combine: runaway processes, wasted budget, oversized inputs, and caps that stay invisible.

1. A timeout must terminate the whole process tree, not one PID.
- Signaling only the direct child often leaves grandchildren running. They get re-parented to init or the service manager and keep using CPU, tokens, locks, and working directories. Their results can never be delivered because the wrapper that would publish them is gone.
- To fix this, start the job in its own process group or session (setsid, or a new process group). On timeout, send TERM to the negative PGID, wait for a grace period, then send KILL to the group. Where the platform supports it, use cgroups, job objects, or a supervisor that tracks descendants.
- After the kill, verify that no descendants survive, and log any that do. Add a periodic sweep for orphans that match the job's signature.

2. Count completed outcomes against a budget, not attempts or artifacts.
- If a round counter counts output files, runs, or log entries, then an aborted or timed-out run uses up a round without producing a verdict. A process that aborts its own work will exhaust the cap that way.
- Asking callers to avoid starting runs they might abort does not work when the system itself can abort them.
- Instead, record an explicit status for each round (completed with a verdict, aborted, or errored), and count only completed rounds toward the cap.
- Alternatively, write artifacts atomically, only after success. Track aborts separately, with their own limit, so that infinite retries are still impossible.

3. Incremental diffs should survive merges from the base branch when those merges are clean.
- Branches are often kept current by merging the base branch in. A naive incremental diff (changes since the last reviewed commit) then either includes unrelated upstream changes or falls back to reviewing the whole change set. The full fallback is correct only when the merge actually touched the change's content.
- Before falling back, check whether the merge introduced anything beyond its parents. For example, inspect the merge's combined diff, or compare the merge-base-relative diff before and after the merge.
- If the merge was clean with respect to the change, review only the commits after it, or a range diff of the change's own commits. Reserve the full fallback for merges that had conflicts or were resolved by hand.

4. Make cap exhaustion visible when the cap is reached, not when a further call is refused.
- If the 'capped' marker is written only when someone makes one more call and gets refused, a work item that silently reaches its limit never appears in escalation dashboards or queues.
- Instead, emit the cap signal at the moment the last allowed round completes without an approving result. Have monitoring derive the capped state from round records rather than from refusal events.
- When investigating, check every signal the dashboard reads. Confirm whether the item truly never hit a cap, or hit it in a way nothing recorded.

General principle: for any bounded, budgeted automation, make sure four things are true. Bounds stop all the work. Budgets are charged only for useful outcomes. Inputs are scoped to what actually changed. Terminal states are recorded proactively, so nobody has to probe for them.
