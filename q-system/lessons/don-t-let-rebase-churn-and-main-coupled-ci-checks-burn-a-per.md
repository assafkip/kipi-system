---
id: don-t-let-rebase-churn-and-main-coupled-ci-checks-burn-a-per
kind: methodology
title: Don't let rebase churn and main-coupled CI checks burn a per-PR review budget
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Situation: a pull request hits a cap on review rounds even though its only substantive issue was already fixed. The rounds were spent on forced rebases, not on review findings.

Cause 1 (process): nothing serialises concurrent changes to the same file. When several builders change one hot file, each merge forces the others to rebase. If review rounds are counted per PR and each new head counts as a round, every rebase costs a round. The PR approved first loses the most, because it waits longest while others merge.

Cause 2 (design): a CI check compares branch content against the main branch's current state at CI time, not against the branch's own merge base. Any branch cut before a related change landed on main fails that check, whatever the branch touches. An approved PR then cannot merge without merging main, and that merge costs a round.

How to prevent it:
1. Serialise work on shared hot files. Use a lightweight lock, a claim, or a queue so only one in-flight change per file or guard is active at a time. Alternatively, merge an approved PR before starting new work on the same file.
2. Merge approved PRs promptly. Use a merge queue that rebases and re-runs CI automatically, so an approved change is not left waiting while others land.
3. Count review rounds on substantive feedback, not on new heads. A rebase or merge from main with no new reviewer findings should not use up the budget. If the counter is mechanical, exempt head changes that only bring in upstream commits.
4. Make CI checks hermetic to the branch. Compare against fixtures in the branch itself, or against the merge base, not against the live tip of main. If drift from main must be detected, run that check in the merge queue or in a separate non-blocking job, so it does not fail unrelated PRs.
5. When a check fails, first ask whether the failure is caused by the PR's diff or by time or upstream drift. Classify drift failures separately, and fix the check rather than charging the cost to the PR.
6. Before escalating a PR that hit a round cap, check whether its open issues are already resolved on the latest head. If they are, treat the cap as a process artefact, not a quality signal.
