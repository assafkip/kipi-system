---
id: commit-only-your-own-write-set-in-automated-sync-scripts
kind: pattern
title: Commit Only Your Own Write Set in Automated Sync Scripts
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: an automated script stages a narrow set of paths and then commits, but the commit step quietly takes the whole index. Anything already staged by a human or another process rides along. That inflates the commit's scope, triggers hooks and test suites that the script never meant to touch, and causes refusals that look unrelated to what the script changed.

Why it slips through:
- Guards often derive the 'allowed' file set from the staged index itself (e.g., listing cached diffs). The index is then both the input and the check, so it validates nothing.
- Preflight checks often look only for dirty files inside the script's own scope. Staged files outside that scope go unnoticed even though they will be committed.
- Path-scoped hooks and test runners activate on whatever is staged. Foreign staged files pull in gates and suites the script's real changes would never trigger.
- Dry runs often simulate the commit without running hooks. A green dry run then says nothing about whether the real commit will pass, and it can even show foreign files inside the simulated commit without flagging them.

How to do it right:
1. Compute the script's intended write set explicitly, from its own logic and not from the index.
2. Before committing, compare the staged set against the intended set. Fail loudly if anything extra is staged. Alternatively, isolate the work: commit with an explicit pathspec, use a temporary index file, or work in a separate worktree, so pre-existing staged state cannot leak in.
3. Extend preflight checks to cover the entire index and working tree state that can affect the commit, not just the script's own scope.
4. Make dry runs faithful. Run the same hooks and gates the real commit will run, or clearly mark the dry run as hook-free and do not treat it as a go signal. Make the dry run assert that the simulated commit contains only intended paths.
5. Add a regression test: pre-stage an unrelated file, run the sync, and assert that it is either refused up front or that the unrelated file stays out of the commit.

Separate the latent issues: when investigating, check whether the foreign content would fail gates on its own merits. Examples are rules that have been superseded but not yet updated in the gate, or validations that already fail at the current head. Track those as independent fixes so they are not mistaken for the sync bug, or masked by fixing it.
