---
id: verify-a-gate-is-actually-used-before-trusting-it
kind: methodology
title: Verify a Gate Is Actually Used Before Trusting It
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a system defines a formal gate (for example, a closure path that requires specific evidence or receipts before an item can be marked done), do not assume it is in use just because it exists. Check whether the real operational path invokes it.

Method:
1. Identify the real path. Find the automation or worker that actually performs the action (closing, merging, releasing) and trace what it calls. Do not rely on design docs or intent.
2. Search for the gate's entry point inside that path. A zero-hit search is weak evidence unless it is validated.
3. Validate every zero with a known-answer control. In the same scope, search for something you know must be present, such as a helper the worker definitely calls or a commit you know exists. If the positive control hits and the gate search returns nothing, the zero is real and not a broken query, wrong scope, or missing history.
4. Check history as well as the current state. Search version history for the gate's identifier to find out whether it was ever wired in and later removed, or never wired in at all.
5. Measure outcomes directly. Over a fixed recent window, count how many items were closed by the gated path versus the total closed, and report the ratio (for example, 0 of N). Use the evidence the gate would produce, such as verification stamps or receipt records, as the signal.
6. Recount a known sample. If an earlier sweep claimed that specific records exist, recount them yourself to confirm your counting method finds them. Then apply the same method to the other scopes.
7. Tag each claim by confidence. Mark facts you re-derived yourself as confirmed and facts carried over from earlier work as reported, so readers know what was independently checked.
8. Keep the check read-only and say so explicitly, so the report is clearly an observation and not an intervention.
9. Lead with a short answer: a yes or no, the headline count, a one-line definition of the gate and what it requires, and where the real path bypasses it.

Why it matters: a gate that exists but is never invoked creates false assurance. Validated zeros and direct outcome counts are what separate 'we have a control' from 'the control is in effect.'
