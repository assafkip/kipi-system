---
id: size-repair-step-timeouts-separately-and-treat-a-timeout-as-
kind: methodology
title: Size repair-step timeouts separately, and treat a timeout as its own outcome
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a pipeline has a step that repairs an existing artifact (revising a draft, patching output, fixing a failed check), do not route it through the same call path and time budget as the step that creates the artifact from scratch. Repairs often get larger inputs (the full artifact plus the critique) and may be called more times than expected, so a budget tuned for generation can be too tight, or simply wrong for the job.

How to apply:
1. Give each kind of call its own timeout, chosen from the latency you actually measure for that kind of call. Record which budget was applied on every logged model or tool call, so a timeout is visible in the logs.
2. Keep three outcomes apart: 'returned a usable result', 'returned empty or unusable', and 'timed out or errored'. Never collapse them into one null. A timeout is an infrastructure fact, not a judgment about the artifact.
3. Make the caller's policy follow the outcome. If the rule says fixable defects get repaired rather than thrown away, a repair timeout should trigger a retry with a longer budget, or a fallback that keeps the best artifact so far. It should not mark the artifact as rejected.
4. When repair rounds can grow (extra passes for repeated failures, for example), check that the total time and the per-call budget still fit the worst case.

How to investigate a recurring failure:
- Look for the same signature across past incidents, such as a duration sitting just above a round number. A cluster of failures at exactly the timeout value means the clock is the cause.
- Read every field on the failing call record, including the timeout and duration. Don't stop at the first plausible explanation. Earlier fixes (for example, to how a failure is classified) can be real and still not be the whole cause.
- Rule out each of the other hypotheses directly. Check whether the repair step ran, and whether the defects were scoped as local or as whole-artifact.

Check the quality bar against known-good references:
- If a gate keeps rejecting output, run the same gate live on a handful of trusted, human-made examples of the target style. Record how many fail each criterion and save those verdicts as a calibration artifact.
- A criterion that fails most of the known-good examples is miscalibrated. Loosen it, rewrite it, or drop it. Don't keep pushing generated output toward a bar the reference material does not meet.
- Re-run this calibration whenever criteria or the judging model change.
