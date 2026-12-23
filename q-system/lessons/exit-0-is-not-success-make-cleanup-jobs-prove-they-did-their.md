---
id: exit-0-is-not-success-make-cleanup-jobs-prove-they-did-their
kind: pattern
title: Exit 0 Is Not Success: Make Cleanup Jobs Prove They Did Their Work
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: a scheduled maintenance job (cleanup, reaper, compactor, sync) runs on time and exits 0. Health monitors that read exit codes report it healthy. Meanwhile the resource it is supposed to protect keeps degrading, because the job is quietly doing nothing. Three independent defects usually combine to produce this. Fix all three.

1. Do not file partial failure as a neutral outcome.
- When an attempted action fails (for example, a salvage or backup step that must succeed before deletion), do not file the item under a benign bucket like "kept" or "skipped". Use a distinct outcome such as "attempted_failed".
- Separate intentional non-action (the policy said to keep the item) from failed action (we tried and could not). Only the first is neutral.
- Derive the exit code from failed attempts too, not only from hard errors. A run that attempted N actions and completed 0 must exit non-zero, or at least degraded.
- Test: one unit test where every attempted action fails. Assert a non-zero exit code.

2. Compare plan against result on every run.
- Before acting, the job usually knows its plan: N candidates, and a target state such as free space above a threshold. After acting, it knows its result.
- Emit a structured run record with planned, attempted, succeeded, failed (with reasons), and goal_met (bool).
- Treat success ratio below a threshold, or goal_met == false while there were candidates, as a failure signal. Report the result as "planned 13, did 1", never just "done".
- Add bounded self-healing: capture the error, apply a targeted fix or an alternate path, re-run only the failed step, cap the retries (about 3), and log every attempt.
- Write the run record where an independent auditor reads it. A job that writes no run log cannot be audited, and audit coverage should flag jobs that write none.
- Apply the same discipline to manual runs. An operator holding a dry-run list who stops after a failure, without retrying or recording what failed, repeats the defect by hand.

3. Check the assumptions behind alert suppression.
- Teams often route a noisy alert (for example, low resource) to a drop or noise sink, on the grounds that the system self-recovers: the jobs pause at the threshold and the cleanup frees space.
- That reasoning is only valid while the self-recovery mechanism works. Record the assumption explicitly next to the suppression rule.
- Make the suppression conditional. Drop the symptom alert only while the recovery job reports goal_met recently. If the symptom persists across K recovery cycles, or the recovery job reports no progress, escalate to a real consumer.
- Periodically list every suppression rule along with the assumption it depends on, and test each assumption.

General checks:
- For every scheduled job, ask: "If it did nothing at all, would any instrument notice?" If not, add an output-based check, not just a liveness or exit-code check.
- Monitor the outcome metric directly (the trend of the protected resource), alongside the job's health.
- Treat "healthy job plus worsening outcome" as a high-priority alert in itself.
