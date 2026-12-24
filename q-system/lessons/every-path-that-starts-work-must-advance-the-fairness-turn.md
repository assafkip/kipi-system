---
id: every-path-that-starts-work-must-advance-the-fairness-turn
kind: methodology
title: Every path that starts work must advance the fairness turn
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a scheduler rotates turns among queues (repos, tenants, workers), the rotation often rests on an unstated assumption from its first design: that there is exactly one way to start work, so 'start something' and 'take a turn' are the same event. Later features add new start paths (parallel slots, capacity refills, opportunistic fills when something frees up mid-cycle) and each tends to bring its own small exemption from the turn logic. Each exemption looks reasonable alone. Together they can cover nearly every start, so one queue keeps winning while others with ready work starve.

How to prevent it:
1. Write the invariant down explicitly: every code path that starts work must consume or advance the turn, with no exceptions unless they are named and justified. Put it next to the turn logic and in review checklists.
2. Route all starts through a single choke point that both picks the next queue and advances the turn, so new start paths cannot skip it by accident.
3. When adding a new way to start work, ask directly: does this move the turn? If not, why not, and what does that do to fairness when combined with the existing exemptions?

How to diagnose recurring symptoms:
4. When several fixes each patch a variant of 'a queue with ready work was passed over' at the spot where it showed up, group them as one class of bug. Track the count, and once it passes a small threshold (for example three), stop patching symptoms and ask the structural question: who gets the next turn, and does every kind of start move it?
5. List each prior fix with what it fixed and what it left unaddressed. The gap that every fix left is usually the real root cause.

How to test it:
6. Test the rotation under saturation, not only when slots are free. Have every queue busy, then release capacity repeatedly and check which queues the starts go to.
7. Assert on where work went, not only how much. A test that counts how many runs started will pass while fairness is broken. Check the distribution across queues over many cycles, and check that no queue with ready work goes more than N turns without a start.
8. Add one test per start path that checks it advances the turn.
