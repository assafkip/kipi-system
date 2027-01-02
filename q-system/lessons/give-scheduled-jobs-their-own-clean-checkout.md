---
id: give-scheduled-jobs-their-own-clean-checkout
kind: pattern
title: Give scheduled jobs their own clean checkout
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Recurring automated jobs (syncs, catch-up merges, builds, report generators) should operate on a dedicated working copy of the repository that no human edits by hand. Do not point them at the directory you use for interactive development.

Why: a working directory that people edit almost always holds uncommitted changes, stashed experiments, or half-finished branches. When an unattended job tries to pull, merge, rebase, or check out in that directory, those local edits conflict with the update and block the job. It then fails silently or waits for manual cleanup. The job's results also become nondeterministic, because they depend on whatever state the human left behind.

How:
1. Create a separate clone or worktree reserved for automation, in a location that is clearly marked as not for manual edits.
2. At the start of every run, have the job force that copy into a known state: fetch, then hard-reset to the target branch and clean untracked files. If the copy is missing or corrupt, re-clone it.
3. Keep all automation configuration and credentials pointed at this copy, never at the developer workspace.
4. If the job must push changes, commit them from the dedicated copy only. Treat any local modification found there at startup as a bug to log, not as state to preserve.
5. When setting up a new scheduled job, audit its working-directory setting as part of the setup checklist.

Scope: this matters only for repositories touched by scheduled or automated processes. One-off manual edits in a normal workspace need no special handling.
