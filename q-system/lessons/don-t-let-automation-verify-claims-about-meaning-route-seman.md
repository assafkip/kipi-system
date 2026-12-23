---
id: don-t-let-automation-verify-claims-about-meaning-route-seman
kind: methodology
title: Don't let automation verify claims about meaning; route semantic closure through a reviewed artifact
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated gate is asked to confirm that some artifact 'enforces' or 'addresses' a written requirement, it is being asked to judge meaning. Code can confirm structural facts (a named check exists, it runs, it can fail) but cannot confirm that the check is actually about the requirement, especially when the same agent that wants the item closed also chooses which artifact to pair with which requirement. A verifier that only needs one valid-looking pair will be satisfied by a real check borrowed from an unrelated requirement.

Recognize the failure shape: if successive fixes each add more mechanics around a claim the closing agent authors (keyword matching, then relational matching, then counting, refusing configurations, growing deny lists of excluded files), the same finding class has recurred across rounds. Treat a second recurrence as proof the design is wrong, not as a prompt for a third patch. A growing exclusion list is a strong signal you are patching symptoms.

Fix the shape instead:
1. Enumerate every exit path by which an item can be marked complete. Any path that bypasses the human or model reviewer (e.g., an 'already done, nothing to change' shortcut) is an unreviewed closure and must be removed or redirected.
2. Require semantic closure to produce a small, reviewable change: a durable record in a versioned artifact (e.g., a field linking the requirement to its enforcing check), which goes through normal review where a judge reads the pairing and decides if it is meaningful.
3. Keep the source of truth for outcomes consistent. If one component infers 'refused' from a tracker state while another writes a different state, or if a refusal is recorded only in free-text comments, the decision is neither durable nor reviewed. Record refusals and accepted exceptions in the same versioned, validated artifact, with a date and reason, so they pass review like any other change.
4. Limit automation to what it can truly verify (existence, executability, ability to fail, schema validity of the record) and leave the meaning judgment to review.

Rule of thumb: if the party that benefits from closing an item also picks the evidence, a script cannot be the judge; a reviewed diff must be.
