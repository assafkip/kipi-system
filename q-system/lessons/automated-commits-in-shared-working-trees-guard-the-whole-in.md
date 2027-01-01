---
id: automated-commits-in-shared-working-trees-guard-the-whole-in
kind: methodology
title: Automated Commits in Shared Working Trees: Guard the Whole Index, Make Alerts Actionable, Route Blockers to Someone Who Acts
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: a scheduled job commits automated changes into a working copy that humans or other processes also touch. It fails silently for several cycles in a row. The usual cause is three separate gaps that add up: a hidden dependency on shared state, alerts that carry no diagnosis, and blocker labels that nobody owns.

1. Treat the whole staging area as an input, not just your own paths.
- A commit takes everything that is staged, not only the files your job changed. Other people's staged work gets pulled into the automated commit and through its pre-commit checks. A failure in their files then blocks your job.
- A 'clean tree' precondition that checks only the job's own paths will miss this.
- Pick one fix and apply it consistently:
  (a) Refuse to run if anything at all is staged, and say what is staged.
  (b) Commit only explicit paths, so the commit ignores everything else in the index.
  (c) Run the job in its own isolated worktree or clone, so nothing else is shared.
- Prefer (c) for unattended jobs. Use (b) as a minimum.
- Write a test for this. Stage an unrelated file, run the job, and assert that the job neither commits that file nor fails because of it.

2. Make every failure alert self-diagnosing.
- An alert like 'step X failed, see log' will be deprioritized, sometimes by automated triage that is looking for a concrete code path.
- Every automated alert should name:
  - which instance or target failed;
  - the exact command or step;
  - the failing check or test and its key error lines;
  - how many consecutive runs have failed.
- Add a contract test that fails the build if an alert template is missing any of these fields.
- Make sure auto-triage and auto-close rules cannot close a recurring failure alert just because it is vague. Vagueness should trigger enrichment, not dismissal.

3. A blocker label needs an owner who actually acts.
- Classifying a failure as 'blocked on person/role Y' and then suppressing it as an expected refusal is only safe if Y really watches and handles that class of problem.
- Check each blocker category against who really responds. If the labeled owner never acts on that kind of state, the label just hides the failure.
- Route blockers to the team or on-call that operates the system.
- Let suppression expire after N cycles and then escalate.
- Don't let a tracking ticket close because of an unrelated event, such as an automation reacting to some other merge. Close it only when the original failing check passes again.

4. Close the loop on known issues.
- If a side effect was already spotted and logged but never fixed, it will recur.
- Treat 'observed spillover' records as work items that have an owner and a due date, not as notes.

Review checklist for any unattended committer:
- Isolated checkout, or explicit-path commits?
- Precondition checks the full index?
- Test with foreign staged files?
- Alert names target, command, failing check, and streak?
- Triage cannot auto-close it?
- Blockers go to an owner who acts, with suppression that expires?
- Tickets close only when the check itself verifies the fix?
