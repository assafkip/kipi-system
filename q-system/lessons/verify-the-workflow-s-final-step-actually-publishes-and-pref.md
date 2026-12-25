---
id: verify-the-workflow-s-final-step-actually-publishes-and-pref
kind: methodology
title: Verify the workflow's final step actually publishes, and prefer one anchored check over layered guards
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two failure modes can quietly burn an iteration budget in automated review loops.

1. Instructions that never complete the loop. If a documented command runs a review or check but omits the flag or step that publishes the result (posting the approval, writing the status, recording the verdict), every follower of those instructions does all the work and still stalls at the retry or round limit. The outcome exists locally but is never seen by the gate. Before handing out a procedure, trace it end to end and confirm the last step produces the externally visible signal the next stage waits on. When a loop hits its cap with a 'passing' result, first check whether that result was ever published.

2. Layered fixes that keep generating new findings. When a change needs to detect or modify something precisely, such as whether a line or entry is already present, avoid stacking several partial mechanisms (a scoped hash, an idempotency marker, special-case handling for comments or variants). Each layer adds edge cases, and each fix tends to expose the next gap, so reviews never converge. Replace the stack with one simple, anchored rule, for example an exact whole-line match bounded at start and end. It is easier to reason about, easier to review, and closes the whole class of spoofing and near-match cases at once.

3. Make sure adversarial tests can fail. A test meant to prove that a spoofed or look-alike input is rejected is only useful if it would fail against the vulnerable version. Write it first, run it against the naive implementation, and confirm it goes red before trusting it as green. A fixture that passes no matter what gives false confidence and invites another review round.

Checklist: does the procedure publish its result; is the detection logic a single anchored rule rather than several partial ones; has each negative test been seen failing.
