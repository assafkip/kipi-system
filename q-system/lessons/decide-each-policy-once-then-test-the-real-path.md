---
id: decide-each-policy-once-then-test-the-real-path
kind: methodology
title: Decide Each Policy Once, Then Test the Real Path
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: one review surface keeps coming back with change requests. Each fix closes the finding the reviewer named, and the next round finds the same problem somewhere nearby. The usual cause is that a single decision is being made in two places, and each place has its own rules or inputs.

How it happens:
- One copy of the decision sits early in the flow. Examples: whoever composes a message decides whether it may be delivered, or a scheduler decides which periodic task is due.
- A second copy sits later. Examples: the delivery component re-checks deliverability, or a watchdog decides independently which task is overdue.
- The two copies use different guards or different time sources, such as their own clock, timezone, or day boundary.
- A review finding points at one copy. Someone patches that copy. The other copy drifts. The next review finds the gap.

How to prevent it:
1. When a finding touches a policy decision, ask: where else is this same question answered? Search for every place that makes the decision, not just the line the reviewer cited.
2. Collapse the duplicates into a single authority.
   - Use one function or module that owns the rule.
   - Inject one shared clock or time source.
   - Have the other sites call that authority. They should not re-derive the answer.
   - If a later stage must re-check for defense in depth, it should call the same authority, not keep a parallel rule.
3. Fix the contract, not the instance. If you find yourself patching the same concept a second time, stop and consolidate.

How to test it:
- Do not only assert that the fix is present, for example that a string or flag appears in the output. Assert the end-to-end path. Push a produced artifact through the real downstream consumer and check the actual outcome.
- For decisions made by cooperating components, run them together against one shared, controllable clock or input. Assert that they agree, especially at boundaries: midnight, timezone shifts, the edges of a window, and items that are just allowed or just blocked.
- Add one regression test per finding that exercises the full path. That way a fix to one copy cannot pass while the other copy is still wrong.

Review heuristic: repeated rounds on the same surface are a signal of a duplicated decision with an implicit contract between the copies. Before the next push, list each decision point and confirm it has exactly one owner and one cross-component test.
