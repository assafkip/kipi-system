---
id: prove-fixes-where-they-run-and-close-every-path-to-the-old-b
kind: methodology
title: Prove fixes where they run, and close every path to the old behavior
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a bug you already fixed shows up again, first check whether the fix ever reached the environment that actually runs the work. Then check whether the fix closed every path to the bad behavior.

1. Verify the running environment, not the repository. Long-lived checkouts, runner hosts, and pinned deployments drift from the main branch. They take local commits and miss upstream merges. Before you investigate any recurrence, compare the running code to main: commits behind and ahead, the date of the last merge, and whether the specific fix commits are present. If the fix is missing, the root cause is delivery, not the code.

2. Define "done" as proven in production. Closing a fix because it passed in a fresh worktree or branch only proves it works where it was built. Require the proof run to happen in the same environment and through the same entry point that failed. Otherwise the ticket closes while the failure keeps happening.

3. Add an automated staleness gate. Before a supervised or high-stakes job runs, check the executing code against main. If it is behind, block the job or warn loudly. Better still, route such jobs to a runner pinned to main, so drift cannot happen silently. Track how many times the same class of drift recurs. A second occurrence means the guard is missing, not that the fix is wrong.

4. Find every route to the bad outcome. A fix often blocks the obvious route (for example, a lookup that fetched the wrong input). It can leave a sibling branch nearby that accepts the same input from another source (for example, an input already held in context or passed in explicitly). List every path by which the unwanted input can reach the behavior. Gate each path on the conditions it is legitimately meant for, such as which caller or mode it serves.

5. Test the workarounds too. When operators retry with a workaround after a failure, run that workaround against the fixed code. If the workaround still produces the bad result on main, the fix is incomplete.

6. Keep the recurrence history in the root-cause analysis. List the earlier incidents, the open tickets that would have prevented this one, and why each did not take effect. This turns "we already fixed this" into a concrete gap you can close.
