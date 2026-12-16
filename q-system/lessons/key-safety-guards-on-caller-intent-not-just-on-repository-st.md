---
id: key-safety-guards-on-caller-intent-not-just-on-repository-st
kind: pattern
title: Key safety guards on caller intent, not just on repository state
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When adding a guard that blocks an action because the working tree looks 'stale' (e.g., behind the main branch), recognize that the observed state is often normal and intentional for many legitimate callers. A tree-only predicate cannot distinguish the risky case from benign ones, so it either blocks valid work or gets weakened until it no longer protects the target case.

How to apply:
1. Before writing the check, enumerate every caller that can reach the guarded code path: interactive sessions, CI/automation runners, test suites that spawn the real executables as subprocesses, read-only invocations (help, version, dry-run, list/inspect commands), and any wrappers or hooks.
2. For each caller, ask whether the triggering condition (e.g., 'behind upstream') is expected for it. Feature branches and test checkouts are routinely behind upstream by design.
3. Identify the one or two concrete risky scenarios the guard exists to stop, and find a signal that is specific to them: caller identity or mode, whether the operation writes, which checkout or worktree is in use, or an explicit opt-in. Key the guard on that signal combined with the tree state, not on tree state alone.
4. Exempt read-only operations by default. Help and inspection paths should never be blocked by freshness checks.
5. Make test-driven invocations detectable, for example with an explicit environment flag set by the test harness, so subprocesses run from a test checkout are not misclassified.
6. Read prior history on the same check. If an earlier author deliberately kept it as a warning and recorded why, treat that note as an implicit contract and address each stated reason before promoting it to a hard block.
7. Write tests for both sides: the target risky case must be blocked, and each legitimate caller from step 1 must pass. If a test of the target case behaves identically to a benign case, the guard is not discriminating and needs a better signal.
8. If no reliable discriminating signal exists, prefer a loud warning with a clear remediation message over a hard failure.

Warning sign: carving out exemptions one at a time as failures surface (first runners, then tests, then read-only commands) means the predicate is wrong, not merely incomplete. Revisit the signal instead of extending the exemption list.
