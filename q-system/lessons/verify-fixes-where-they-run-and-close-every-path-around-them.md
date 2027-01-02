---
id: verify-fixes-where-they-run-and-close-every-path-around-them
kind: methodology
title: Verify fixes where they run, and close every path around them
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When the same failure keeps coming back after it has been 'fixed', check two things before writing another fix.

1. Does the runtime actually run the fixed code? A long-lived deployment, shared checkout, or runner can drift far from the main branch. It may be many commits behind and also carry local commits of its own. Fixes merged to main then never reach it. Symptoms: the failure is identical to one already fixed, and people say 'we fixed this already'. To prevent it:
- Before any attended or high-stakes job runs, check the running code against main. Compare the merge-base, the ahead/behind counts, or a required-fix marker. Warn or refuse when it is stale.
- Better still, pin the job to a runner that always tracks main, so drift cannot happen.
- Make 'proven in the runtime environment' a condition for closing a fix. A proof run in a fresh worktree or dev environment only shows the fix works where it was built.
- Keep a list of recurring incidents. On the second or third recurrence, ask whether the real defect is the deploy path rather than the code.

2. Did the fix close every path to the bad behaviour? A fix often blocks the obvious entry point, such as a lookup, and leaves a sibling branch that leads to the same outcome, such as an object passed in from held state or an explicit parameter. Operators then use that sibling branch as a workaround, and the bug reappears even on fixed code. To prevent it:
- When fixing 'X must not happen in mode M', list every input route into the code that does X, not just the one in the bug report.
- Guard on the mode itself, for example 'in mode M, reject any such input'. Do not guard on how the input arrived.
- Add a test for each route, including workaround routes people are known to use.
- If a branch exists only for another caller, such as an automated pipeline, gate it explicitly to that caller.

For the RCA itself, separate the process cause (the fix never reached the runtime) from the code cause (the fix was incomplete). Each needs its own corrective action and its own proof.
