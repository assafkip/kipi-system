---
id: cleanup-jobs-must-enumerate-from-the-source-of-truth-and-pro
kind: pattern
title: Cleanup jobs must enumerate from the source of truth and protect by explicit rule
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a cleanup or reaper job decides what to remove, three separate failures tend to occur together. Each one hides the others.

1. Enumerate from the system of record, not from naming guesses. If the underlying tool already keeps an authoritative registry of the resources (for example, a version-control tool's own list of the working copies it created), iterate over that registry. A hand-maintained list of name patterns or globs is correct only until someone picks a new name. After that, resources stay outside the job's view and leak without any error.

2. Reconcile what was seen against what exists, and report the difference. Logging only 'kept' and 'removed' cannot reveal coverage gaps. Add a third count: items the authoritative registry lists that the job never evaluated. Make a nonzero value an alert or a failing check. Without this, a human finds each gap by hand, usually much later.

3. Don't let the selection filter double as the safety mechanism. If some resources must never be removed, even though they meet the removal criterion (for example, long-lived pinned checkouts that run scheduled jobs and are naturally 'fully merged'), protect them with an explicit, named rule. Good options are a protected-list check, a marker file, an ownership tag, or a check for whether a running process or scheduler depends on them. When protection comes only from 'no pattern happens to match it', widening the selection looks dangerous. Every fix then adds the narrowest possible pattern, and coverage stays incomplete.

Recommended structure:
- Enumerate everything from the authoritative source.
- Exclude protected items with explicit, logged reasons.
- Apply the removal criterion to the rest.
- Log counts for seen, protected, kept, removed, and unevaluated, and assert that unevaluated is zero.
- Default to keeping anything ambiguous, and give the reason.

Test it with fixtures that include an unconventionally named resource, which must still be evaluated, and a protected resource that meets the removal criterion, which must be kept with an explicit reason.
