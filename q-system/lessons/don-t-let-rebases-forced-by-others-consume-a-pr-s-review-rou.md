---
id: don-t-let-rebases-forced-by-others-consume-a-pr-s-review-rou
kind: pattern
title: Don't let rebases forced by others consume a PR's review-round budget
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: an approved pull request hits its review-round cap even though its only significant finding was already fixed. The rounds were spent on rebases it did not cause, not on its own defects.

Two mechanisms combine to produce this:

1. No serialisation of concurrent work on a shared file. When several builders change the same hot file (a guard, config, or policy file) in parallel, every merge by one builder forces a rebase on the others. If review rounds are counted per PR and every new head counts as a round, the PR that was approved first pays the most, simply because it waits longest.

2. CI checks that compare the branch against the live main branch. A test that checks a branch's artifact against a reference fixture fetched from main at CI time fails on any branch cut before main changed that artifact, whatever the branch touches. An approved PR then cannot merge without pulling in main, and that merge costs a round.

How to prevent it:
- Serialise work on hot shared files. Use a lightweight lock, a claim on the ticket, or a merge queue, so that only one change to a given file is in flight at a time. Otherwise, sequence dependent tickets explicitly.
- Count review rounds by reviewer-requested changes, not by pushes. Exempt pure rebases or merges of main that carry no author diff, or reset approval only when the post-rebase diff of the PR's own changes actually differs.
- Make CI hermetic with respect to the branch. Compare against fixtures that live in the branch itself, or against the merge base, not the moving tip of main. If drift from main must be detected, run that check in the merge queue or after merge, not as a gate on stale-but-correct branches.
- When a PR goes red, first classify the failure as caused by the PR or caused by the environment or base drift before treating it as a review failure.
- Use a merge queue that rebases and tests automatically, so approved PRs land without manual rebase cycles that count against the author.

In an RCA, look for budgets or counters that charge an actor for events triggered by others. Fix the attribution, not just the instance.
