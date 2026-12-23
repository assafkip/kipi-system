---
id: run-pattern-based-scanner-tests-when-your-change-matches-the
kind: methodology
title: Run Pattern-Based Scanner Tests When Your Change Matches the Pattern, Not Just the Intent
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a project uses static scanners or lint-style tests that flag code by syntactic shape (e.g., specific command-line flags, argument layouts, API call forms), decide which tests to run based on what your change textually introduces, not on what it is meant to do.

Why it matters: Scanners match surface patterns. A change whose purpose is unrelated to the scanner's concern can still trip it because it happens to contain the same token or structure. If a minimal-test policy lets you skip such tests because the change 'obviously' isn't in scope, the failure surfaces only in CI, often after review approval. The fix then needs another review round, which may exceed review-round limits or force re-approval.

How to apply:
1. Inventory pattern-based checks in the repo: list each scanner test and the literal shapes it detects (flags, argument vectors, function names, string literals).
2. Before first review, diff your change against those shapes. Any new subprocess invocation, argument list, or call site containing a flagged token makes that scanner test a neighbour of your change, whatever the change's intent.
3. Run every neighbouring scanner test locally alongside the required test, even under a lean or minimal testing contract. These checks are usually cheap and prevent expensive late cycles.
4. If a lean-testing policy exists, amend it: 'required test plus mutants plus any shape-matching scanner tests.' Express the trigger as a mechanical rule (e.g., 'new argv containing flag X') so builders don't rely on judgement about intent.
5. If a match is a legitimate false positive, resolve it before review (allowlist, rename, restructure, or document) so the reviewer sees the final form.

Heuristic: scanners don't read intent, so your test selection shouldn't rely on intent either. Select tests by syntactic overlap.
