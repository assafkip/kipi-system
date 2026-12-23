---
id: key-safety-guards-on-caller-intent-not-just-repository-state
kind: pattern
title: Key Safety Guards on Caller Intent, Not Just Repository State
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When adding a guard that blocks or warns based on repository state (e.g., 'this checkout is behind the main branch, so it is stale'), verify that the state you test for actually distinguishes the harmful case from legitimate ones. Being behind the main branch is the normal condition for nearly every feature branch, test checkout, and CI workspace the moment main advances, so a tree-only predicate will fire constantly on correct usage.

How to apply:
1. Before writing the check, enumerate every caller that can reach it: interactive sessions, automated runners, test subprocesses that invoke the real CLI from whatever tree they run in, read-only or informational invocations (help, version, dry-run), and tooling wrappers. For each, decide whether the guarded condition is a defect or expected.
2. Look for prior art. If an earlier version of the check was deliberately left as a warning, find out why; that decision often records an implicit contract (e.g., 'a branch under test is behind on purpose'). Treat it as a requirement, not as timidity.
3. Key the guard on the combination of state and caller/intent. Identify the specific target scenario (e.g., a mutating operation from a shared, long-lived checkout) and detect the signals that characterize it: the kind of command (mutating vs. read-only), the execution context (interactive vs. subprocess[PATH]), and the location or role of the checkout. If the target case is indistinguishable from legitimate cases using only the tree, the guard is under-specified.
4. Prefer an allowlist of the targeted case over a growing denylist of carve-outs. Carving out one legitimate caller at a time (runners first, then tests, then read-only commands) is a sign the predicate is wrong.
5. Exempt read-only and informational paths by default; a guard meant to protect writes should never block help or inspection.
6. Test the guard from each enumerated caller context, including running the real binary inside the test suite's own checkout, before tightening it from warning to hard failure. Roll out as a warning with telemetry first if the caller set is uncertain.

Red flag: if a review or verification loop keeps finding 'one more legitimate caller' the guard blocks, stop patching exceptions and redesign the predicate around caller intent.
