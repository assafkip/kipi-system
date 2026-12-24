---
id: close-the-invariant-don-t-patch-around-it-lessons-from-multi
kind: methodology
title: Close the invariant, don't patch around it: lessons from multi-round fix churn
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change needs several review rounds and each round finds defects in the previous round's fix, the problem is usually structural, not a series of unrelated bugs. Three habits prevent this churn.

1. Make the outcome record an isolated, final step derived from the exact artifact it describes.
- Identify the single value that states the result of an operation (a status, verdict, or summary). Compute it directly from the artifact you persist, not from a separate variable that tracks a nearby but different thing.
- Write it last, after all cleanup or teardown steps that could fail or mutate state. Alternatively, write it in a way that later steps cannot change.
- State the invariant explicitly: 'the recorded result describes exactly what was saved, and nothing after it can alter it.' Then restructure the code so the invariant holds by construction.
- When a reviewer finds a gap, ask whether the fix closes the gap or only adds a guard beside it. Adding guards next to an open gap creates new code with its own failure modes. That new code is what the next round of review finds.

2. Test the failure class, not only the reported reproducer.
- For each new guard or code path, list how that new code itself can fail. Examples: the cleanup step throws, an unexpected second instance of a resource appears, an operation is slow or times out, a step is retried or runs twice.
- Write a test for each of those failures, preferably with fakes or injected faults so the timing and failure are deterministic.
- Do not rely on a single end-to-end run against a real external system to catch races. An intermittent bug that fires one time in eight will pass most single runs. Force the interleaving with controllable stubs, or loop the scenario many times.
- A green suite only means the reviewer's example is fixed. It does not mean the category of bug is gone.

3. Verify documentation claims against the code, not against intent.
- When docs state a guarantee (for example, 'verification fails if any file changes'), read the implementation that enforces it before merging. Look for exemptions, allowlists, or special cases that contradict the claim.
- Either make the code match the claim or make the claim state the exceptions precisely.
- Better still, add a test that asserts the documented property directly, so the doc and the code cannot drift apart silently.

Heuristic: if a second review round finds a bug in the first round's fix, stop adding patches. Re-derive the invariant, restructure so it holds by construction, and enumerate the new code's own failure paths before resubmitting.
