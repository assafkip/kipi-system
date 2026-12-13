---
id: don-t-route-new-content-types-through-a-gate-calibrated-for-
kind: pattern
title: Don't Route New Content Types Through a Gate Calibrated for a Different Register
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated quality gate (style checker, similarity floor, voice-match filter, linter) repeatedly holds output for a new kind of task, check whether the task was forced through a lane built for something else before tuning the content.

**Pattern: a borrowed lane carries a hidden contract.**
A gate that scores output against a reference set encodes an assumption about what 'good' looks like. That assumption was usually set by the original use case. If a new content type has no counterpart in the reference set, the gate measures it against the wrong baseline. Drafts that happen to resemble the original genre pass. Drafts whose subject matter pulls them toward another register get held, however well they are written. Repeated holds on one input while similar inputs pass is the signature of this mismatch, not of bad drafting.

**How to apply:**
1. On a repeated hold, first ask: does the reference corpus contain anything in this register? If not, the gate cannot judge this output fairly.
2. Prefer a dedicated lane with its own reference set or thresholds for each distinct content type over stretching an existing lane. If the volume doesn't justify a lane, route the item to explicit manual review instead of retrying against a mismatched gate.
3. When a policy change revives a previously retired workflow, even for a narrow scope, check that the tooling to carry it exists too. Reopening the policy without restoring a path forces the work to borrow whatever lane is nearest.

**Make holds diagnosable.**
A gate that reports only rule IDs or violation labels on a hold, without showing the held artifact or the offending span, turns every retry into guesswork. The same violation can then repeat across rounds with no way to find the triggering token.
- On any hold, emit the full held output, or a path to it, alongside each violation, with the matched span or offset.
- Add a test asserting that hold output includes the artifact and match location, so this diagnostic stays in place.
- Treat 'same violation N rounds in a row' as a signal to stop retrying and inspect, not to regenerate again.

**Checklist before a new content type uses an existing pipeline:** Is there a reference set for this register? Are the thresholds meaningful for it? Does a hold show what was held and why? Is there an owner lane, or is this borrowing one?
