---
id: isolate-scheduled-jobs-in-a-dedicated-clean-checkout
kind: pattern
title: Isolate scheduled jobs in a dedicated clean checkout
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Recurring automated jobs (cron tasks, catch-up syncs, scheduled builds, auto-merges) should operate on their own dedicated copy of a repository, never on the working directory where people make manual edits.

Why: a shared working folder accumulates uncommitted changes, stray files, and half-finished branches. When a scheduled job tries to pull, merge, or rebase there, those local edits conflict with incoming changes and the job stalls until someone intervenes by hand. The failure is intermittent and depends on whatever state the human left behind, which makes it hard to predict and easy to repeat across multiple repos.

How:
1. Create a separate clone or worktree reserved exclusively for automation. Nobody edits it manually.
2. Have the job reset that copy to a known state before each run (e.g. fetch, then hard-reset to the target branch and clean untracked files) so it always starts from the remote's truth.
3. Keep the automation copy auto-updating so it never drifts from upstream.
4. Keep human work in a different folder; changes reach the job only by being committed and pushed.
5. If a job must touch a human's working folder, have it detect a dirty tree up front and skip or alert rather than attempting a merge.

Scope: apply this to any repo that has scheduled or automated jobs acting on it. One-off manual edits with no automation involved don't need a separate checkout.
