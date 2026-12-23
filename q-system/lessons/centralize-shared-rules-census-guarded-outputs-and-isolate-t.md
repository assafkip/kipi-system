---
id: centralize-shared-rules-census-guarded-outputs-and-isolate-t
kind: methodology
title: Centralize shared rules, census guarded outputs, and isolate test subprocess environments
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change unexpectedly needs many review rounds, or a test run damages the environment around it, look for three common structural causes.

1. One rule, many independent readers (implicit contract). If several components (reviewers, schedulers, workers, retry logic, test fixtures) each recompute the same decision, such as whether a limit has been reached, from their own inputs, then every change to the rule has to be found and applied in each place. Reviewers tend to find these one round at a time. How to prevent it:
- Put the rule in a single function or module that returns the decision.
- Make every reader call that function instead of re-deriving the result.
- Before changing the rule, search the codebase for every place that computes it, test fixtures included, and list them in the change description.
- Add a test that fails if a reader computes the decision independently, for example by checking that all callers go through the shared entry point.

2. New state with no census against its protections (missing test). When a mechanism writes files or state that a guard is supposed to protect, nothing automatically keeps the two sets in agreement. A new output can be left unprotected, and the gap only turns up if a reviewer happens to read closely. How to prevent it:
- Write a census test that enumerates everything the mechanism writes and asserts that each item is on the guard's protected list.
- Derive both sides from code where you can, such as a declared output list or an instrumented run, rather than hand-copied lists.
- Repeat the census for every mechanism that writes guarded state, not just the one where the gap was found.

3. Leaked tool environment variables in test subprocesses (environmental trigger). Version-control and build tools often export variables that redirect operations to a specific repository, index, or working tree. Hooks are a common example. Test fixtures that shell out to the tool inherit these variables. The tests then pass in a plain shell, fail only under the hook, and can silently modify the real outer repository instead of the temporary one. How to prevent it:
- In the fixture helper that launches tool subprocesses, scrub the redirecting variables explicitly, or pass a minimal allowlisted environment.
- Set the working directory and target path explicitly for every invocation.
- Run the test suite at least once inside the same hook or CI context that will execute it, so environment-dependent failures show up early.
- Never run diagnostics against a shared checkout. Use a disposable clone or worktree.

General heuristic: if review keeps finding new instances of the same class of problem, stop fixing instances. Build the single source of truth, census test, or isolation layer that removes the whole class.
