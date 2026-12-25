---
id: make-unattended-actions-reversible-before-tuning-the-classif
kind: methodology
title: Make Unattended Actions Reversible Before Tuning the Classifier That Triggers Them
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: an automated, unattended step takes an irreversible action (deleting, cancelling, closing, discarding work) when a heuristic classifier over free-form input fires, for example a keyword or pattern matcher over human-written text. Every review round finds a new phrasing that triggers it wrongly. Each fix narrows the matcher, and the false positives move somewhere else.

Why tuning does not converge: a classifier over natural language has a nonzero false-positive rate at every threshold. The cost of a false positive is set by the action, not by the matcher. If the action is reversible, a false positive costs a quick human correction. If it is irreversible, it destroys live work. Improving precision moves the errors around but does not remove them, so a reviewer can always find another one.

How to apply:
1. When a gate keeps failing review on the same class of finding, separate the detector from the action. Ask whether the action has to be destructive at all before you touch the detector again.
2. Prefer non-destructive outcomes for unattended decisions:
   - flag, label or comment instead of close or cancel
   - pause or hold instead of delete
   - queue the action for human confirmation
   - make the action easy to undo
   Once the outcome is reversible, a moderately accurate detector is good enough.
3. Set a stopping rule. If two consecutive fix rounds address the same finding class with detector changes, stop and escalate to a design review of the action itself.
4. When doing root-cause analysis, check whether earlier analyses only prescribed a better version of the same mechanism. If they did, the analysis is anchored on that mechanism. Explicitly list the alternatives that change the consequence rather than the trigger.
5. Treat repeated reviewer advice as a signal. If reviewers suggest the same structural change more than once, act on it or record a reason for rejecting it. Do not quietly keep iterating.

Testing guidance when the decision rule changes:
- Rebuild the fixtures around the new rule's boundary. Fixtures written for the old rule can all pass while the new rule regresses earlier cases.
- Include near-miss cases that hit exactly what the new rule keys on, for example the same identifier with benign wording. Include the opposite as well: different identifiers with alarming wording.
- Keep every case that caused a past review finding as a permanent regression fixture. Rerun all of them on every change to the rule.

Check you can ask at design time: "If this detector is wrong, what does it cost, and can it be undone?" If the answer is "significant cost, cannot be undone," change the action first.
