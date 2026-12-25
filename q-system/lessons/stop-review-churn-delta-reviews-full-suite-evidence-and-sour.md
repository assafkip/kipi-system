---
id: stop-review-churn-delta-reviews-full-suite-evidence-and-sour
kind: methodology
title: Stop Review Churn: Delta Reviews, Full-Suite Evidence, and Source-Verified Assumptions
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change goes through several review rounds and still doesn't land, the cause is usually structural, not the code. Check three failure modes.

1. Later review rounds must be deltas, not fresh full reads.
A reviewer told to look with "fresh eyes" will re-read the whole change every round. If the change grows between rounds, which it will as findings get fixed, each pass turns up new ground. The result is a steady 1–3 new findings per round and no convergence. If your tooling supports a delta or incremental review mode, confirm that the automation that invokes the reviewer actually passes that option after round 1. A policy that says "use delta mode after the first round" does nothing if the main caller never sets the flag. Audit the call sites, not just the reviewer's capabilities. Signal to watch for: reviewer output that says its findings are all new rather than about the latest changes.

2. Measure the full test suite against the baseline before round 1.
Reviewers read diffs, and authors run the tests they think are relevant. Neither catches regressions in distant suites. Before any review round, compare the full CI result for the change against the main branch at the same point in time. Subtract failures already present on main, including known flaky or timeout failures you can confirm on several recent main commits. Everything left is the change's responsibility. Require that this comparison appear in the evidence for each round. Common sources of hidden breakage:
- Tests that stub a tool on PATH break when the change routes calls through a new wrapper. The wrapper may be missing from copied test fixtures (command not found), or it may refuse to run without credentials the test environment lacks.
- Central registries or allow-lists (e.g., exit/terminal-state inventories, lists of scheduled jobs, capability/declaration gates) aren't updated for new entries the change adds.
- New gating logic short-circuits existing test cases.
One read of full CI on day one often shows more problems than several review rounds combined.

3. Verify quantitative assumptions against the authoritative source.
Requirements documents often contain numbers such as quotas, limits, budgets, reset periods, and per-tier allowances. These get restated from memory and drift from reality: wrong amounts, wrong tiers, "calendar month" when the real cycle is per-billing-period with a specific anchor date, or values that are simply unknown. Before designing logic around such a model, check each number against the real config and the provider's official documentation. Write down which values are confirmed, which are assumed, and which are unknown. Code built on an unverified contract will pass review and fail in production.

Checklist for any multi-round change:
- Is round N>1 actually running in delta mode? Check the invocation, not the docs.
- Has full CI been diffed against main's baseline, and is that diff in the review evidence?
- Are new wrappers or indirection layers present in test fixtures and runnable without secrets?
- Are registries and allow-lists updated for every new entry point, exit path, or job?
- Has every numeric or contractual assumption been traced to its authoritative source?
If a change has needed more than two rounds, stop and run this checklist before starting another round.
