---
id: scoped-automated-commits-must-commit-only-their-own-write-se
kind: pattern
title: Scoped automated commits must commit only their own write set
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated step (a sync, generator, or updater) stages its own files and then commits, make sure the commit includes only those files, not whatever else is already in the index. A plain commit after staging picks up anything that was already staged from earlier manual work. That causes three problems. (1) Unrelated changes ship under the automation's name. (2) Path-scoped hooks and checks fire on the unrelated files, so the automation fails for reasons it has nothing to do with. (3) Any 'allowed set' recorded from the staged list silently includes the foreign files, so the guard approves them.

How to apply:
- Compute the automation's intended write set explicitly. Pass that set to the commit as a pathspec (for example, commit with an explicit path list, or use a temporary index), instead of committing the whole index.
- Before committing, compare what is staged against the intended set. If anything is staged outside it, either abort with a clear message listing the foreign paths, or stash or unstage them and restore them afterwards.
- Preflight checks that only look for dirty files inside the automation's own scope are not enough. Also check for staged or dirty paths outside the scope, because those are what leak into the commit.
- Remember that path-scoped hooks and test selectors key off the staged file list. One stray staged file can pull in a whole unrelated test suite or policy gate. When a scoped commit unexpectedly trips a gate, first check what else was in the index.

Dry-run fidelity:
- A dry run that builds a model commit without running hooks cannot predict whether the real commit will pass. Run the same hooks, gates, and staged-scope test selection in the dry run that the real commit will run.
- Make the dry run assert that the model commit contains only the intended paths. If it contains extra files, fail the dry run instead of reporting it clean.
- Treat 'dry run green' as meaningful only once the dry run and the real path share the same checks.

Latent policy drift:
- When a policy decision narrows or supersedes an automated gate rule, update the gate in the same change. Otherwise legitimately approved content will be rejected later, and the rejection can be mistaken for the bug under investigation.
- During root-cause analysis, separate the actual cause from latent blockers you find along the way. Record the latent ones as their own follow-ups so they don't muddy the fix.
