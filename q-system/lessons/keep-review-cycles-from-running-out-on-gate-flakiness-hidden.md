---
id: keep-review-cycles-from-running-out-on-gate-flakiness-hidden
kind: methodology
title: Keep review cycles from running out on gate flakiness, hidden fixture readers, and late scope rulings
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Use this when work goes through a fixed number of review rounds and each round costs a commit, a CI run, or a reviewer pass. Three separate failures can use up the budget before the fix is merged. Each has its own guard.

1. Keep wall-clock assertions out of pre-commit gates.
- A hard timing assertion can describe a real limit correctly, such as a hook's actual timeout. It is still a poor commit gate on shared or overloaded machines. It fails because the machine is busy, not because of the change, and it blocks commits that never touch the timed code.
- Move timing checks to a dedicated job with controlled resources, or into CI with retries or tolerance bands.
- If a timing check must stay local, run it only when the changed files touch the timed path.
- Use a generous margin, or measure relative to a baseline taken on the same run.
- Treat a timing failure on an unrelated change as a defect in the gate.

2. Before re-syncing, regenerating, or overwriting a fixture or derived artifact, list everyone who reads it.
- Search for every test, script, and tool that reads the artifact. Write that list into the task scope.
- Diff the artifact against its claimed source before overwriting it. Look for anything that exists only in the copy: headers, comments, usage restrictions, notes recorded during review.
- If the copy holds the only record of a reviewed decision, move that decision into the source first, then regenerate.
- Treat "just re-sync the fixture" as a scoping red flag until the reader list is known.
- A copy that has drifted from its source can still be the only home for intent that someone signed off on.

3. Settle merge-blocking policy early, and match it to the rounds left.
- Settle rules that change severity, such as "no spillover" or "every major must be fixed in this change", at kickoff or in round 1.
- If a stricter rule arrives late, do not silently turn findings already deferred to a follow-up log into blockers. Do one of these instead:
  - keep the deferral and apply the new rule from the next change on;
  - explicitly grant an extra round for the fixes the new rule requires;
  - split the newly blocking items into a separate change.
- When you reach the final round, check that every open blocker has a fix that is built, committed, and verified. A fix that is built but not committed still counts as open.

General rule: when the review budget runs out, ask which round was spent on something unrelated to the change. Common causes are environmental noise in a gate, a scope that missed hidden dependents, and policy that moved mid-review. Remove that cause at its source.
