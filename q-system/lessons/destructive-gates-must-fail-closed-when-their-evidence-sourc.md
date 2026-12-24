---
id: destructive-gates-must-fail-closed-when-their-evidence-sourc
kind: pattern
title: Destructive gates must fail closed when their evidence source errors
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated check both decides and acts (for example, a gate that deletes, reverts, or strips content when a condition looks false), treat "the tool could not answer" as a separate outcome from "the answer is no". Otherwise a transient failure in the evidence source turns into permanent data loss.

How to apply:

1. Make every query tri-state. When you shell out to a version-control or lookup tool, map exit codes explicitly. One code means "not found" (for git, a pathspec miss is typically exit 1). Fatal codes mean "broken" (for git, typically 128). Treat anything else as unknown. Only a clean "not found" may justify the destructive branch. Errors, timeouts, and unknown codes must take the preserving branch: keep the file, skip the repair, and log loudly.

2. Route all subprocess calls through one hardened helper. If the codebase already has a wrapper that sanitizes the environment, use it for every call, and review for direct calls that bypass it. For git this means scrubbing inherited GIT_* variables such as GIT_DIR, GIT_WORK_TREE, and GIT_INDEX_FILE. A leaked variable can silently point the command at the wrong repository.

3. Treat shared state as a cross-session blast radius. Linked worktrees, shared caches, and shared config files mean one process's misconfiguration can break the tool for every concurrent session reading the same store. Tests that export tool-specific environment variables or point at a real repository's internals should run against throwaway repositories in isolated temp directories, never against a live shared one.

4. Remember that transient faults cause permanent damage when the action is irreversible. A fault that clears in minutes still leaves its destructive effects behind. Prefer reversible actions such as quarantine, a staged revert, or a flag for human review over immediate deletion. Consider requiring the same verdict on a retry or a second signal before destroying anything.

5. Test the unhappy path of the evidence source, not just the logic. Reproducers built only on healthy repositories will never exercise this failure. Add tests that make the underlying tool fail: a corrupted or missing repository, a poisoned environment, an injected fatal exit code, or a timeout. Assert that the gate preserves state and reports an error instead of acting.

Rule of thumb: any function whose false result triggers deletion must be unable to return false on an error path. Audit for this explicitly in code review.
