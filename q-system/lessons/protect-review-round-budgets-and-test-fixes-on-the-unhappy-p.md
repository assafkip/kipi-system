---
id: protect-review-round-budgets-and-test-fixes-on-the-unhappy-p
kind: methodology
title: Protect Review Round Budgets and Test Fixes on the Unhappy Path
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change goes through a capped number of review rounds, two failure modes burn the budget early. Guard against both.

1. Do not let tooling failures consume review rounds.
- Never wrap an automated reviewer in an outer timeout that is shorter than the reviewer's own time bound. A killed run posts nothing, but it may still count as a round.
- Make round counting depend on a completed, posted review rather than on an invocation attempt. If that is not possible, treat any aborted run as a reason to check and correct the counter before continuing.
- Before starting a review, compare the wrapper timeout, the tool's internal limit, and the expected runtime. The outer limit should be the largest of the three.

2. Exercise every fix on the failure path before resubmitting.
- Late-round findings tend to sit in code added to fix earlier findings. That code is usually tested only on the happy path, so give it extra scrutiny.
- Shell scripts under strict unset-variable mode: any diagnostic or error message that references a variable must use a default expansion, such as ${VAR:-unset}. Otherwise the error path itself aborts with a different exit code. Test this with an empty environment, for example `env -i`, so that unset variables are actually unset.
- Atomic writes and backups: write temp and backup files to a private, user-scoped location, or make sure they are ignored by version control. Never leave them next to the target inside a shared or public repository. Resolve symlinks and canonicalize the target path before the atomic rename, so the replacement lands on the real file.
- Consistency: when one command gains a helpful error hint, such as how to resolve an ambiguous name, apply the same hint to sibling commands that hit the same condition.

3. Process checklist before each resubmission:
- List every line changed since the last round.
- For each one, trigger its error branch at least once: missing input, unset environment, unwritable path, symlinked target.
- Check that no new artifacts appear in the repository working tree, using a status check.
- Confirm the previous round actually produced a review, so the round count reflects real feedback.

When the cap is hit anyway, hand the work to a fresh implementer. Give them a precise list of the findings, each paired with its concrete remedy, instead of attempting another rushed iteration.
