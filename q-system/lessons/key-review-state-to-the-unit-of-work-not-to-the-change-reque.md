---
id: key-review-state-to-the-unit-of-work-not-to-the-change-reque
kind: methodology
title: Key review state to the unit of work, not to the change-request number
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated pipeline escalates stuck work by opening a successor change request (a new pull/merge request at the same commit), every piece of state keyed to the old request number silently resets or vanishes, while state keyed to the commit is inherited unchanged. Audit and design for this explicitly.

1. Inventory state by its key. For each record the review system writes (verdicts, secondary-reviewer results, review notes, cap or limit markers, limit-raise overrides, per-reviewer stamps, CI-failure records, commit statuses), write down what it is keyed on: request number, commit SHA, branch, or work item. Sort each into three buckets: LOST or RESTARTED on succession (request-keyed), KEPT (work-item or branch-keyed), and INHERITED (commit-keyed). Inherited state is the dangerous one, because a status like 'approved' or 'pending' will carry a description written for the predecessor and can mislead gates into treating the successor as already handled.

2. Re-key intentionally. Anything that represents judgment about the work (findings, verdicts, round counts, caps, overrides) should be keyed to the work item plus commit, so a successor at an unchanged head picks it up. Keep only genuinely transport-specific data per request. If you re-key one counter (like round count), re-key its siblings (cap markers, raises) at the same time, and write overrides for every reviewer engine, not just the primary one.

3. Name the closer. For each successor path, trace in code which actor is supposed to act on the fresh request and under what condition. Check for: requeue paths that rely on a worker that deliberately ignores recently started items for a long staleness window; one-shot re-reviews at an unchanged head that just reproduce the same answer; periodic redrivers whose eligibility test (e.g. 'gate posted' or 'reviewer slot failing') is satisfied by an inherited pending status, so they skip the request forever; and redrivers that offer a re-review which overwrites prior findings instead of carrying them forward. If no actor's condition is reachable, the successor is orphaned.

4. Fix the contract, not just the instance. An escalation step that changes the runner or adds root-cause analysis must either (a) change the head so commit-keyed state no longer applies, or (b) explicitly hand off: copy or link work-keyed state, reset or rewrite inherited statuses with successor-specific descriptions, and enqueue a named actor with an eligibility condition that the successor actually satisfies.

5. Test the succession. Add tests that create a successor at an unchanged head and assert: findings and verdicts are visible, caps and overrides still apply, inherited statuses are not treated as fresh approvals, and exactly one actor picks the request up within a bounded time. Also assert that a re-review never destroys prior findings.

Rule of thumb: a new identifier created as a side effect of escalation must not be the key for anything that describes the work itself.
