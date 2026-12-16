---
id: close-the-gap-not-the-symptom-preventing-serial-fix-rounds
kind: methodology
title: Close the Gap, Not the Symptom: Preventing Serial Fix Rounds
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change needs repeated review rounds and each round finds defects in the previous round's fix, the problem is usually structural rather than a string of unrelated bugs. Three habits prevent it.

1. Make the final result a single, isolated computation. If an operation produces a verdict or summary that describes an artifact (a saved file, a response, a record), compute that verdict from exactly the same data that was persisted, at the moment of persisting it, and make it immutable afterward. Do not derive it from a separate variable that tracks a similar but different value, and do not compute or overwrite it after cleanup or teardown steps that can fail or change state. Before patching a reported defect, ask which invariant was missing (for example: 'the verdict describes exactly the bytes saved, and nothing after that point can change it'). Enforce that invariant structurally. Do not add a guard next to the gap. Each local guard is new code with its own failure modes, and it invites the next round of findings.

2. Test the failure class, not just the reviewer's reproducer. When you add a guard or a fix, write tests for the specific case that was reported and also for the failure paths of the new code itself: cleanup throwing, duplicate or unexpected inputs arriving, slow or timed-out operations, retries re-entering the same section, and partial failures. Exercise these with deterministic fakes or injected faults that can force each ordering and error. A single end-to-end run against a real external system cannot reliably expose intermittent races. A suite can stay green while a 1-in-N race is live. If timing matters, control the timing in the test.

3. Verify documentation against the code, not against intent. Any doc statement that claims a guarantee (for example 'verification fails if any file changes') must be checked against the actual implementation, including its exemption lists, allowlists, and special cases. Write the claim by reading the code back, or narrow the claim to match it. Better still, add a test that asserts the documented property, so the doc and the behavior cannot drift apart silently.

A quick self-check before sending a fix for re-review: Did I close the invariant or only add a guard? Have I tested how my new code fails? Does every documented guarantee match the code exactly?
