---
id: select-pre-push-tests-by-dependency-not-by-name-and-guard-ca
kind: methodology
title: Select pre-push tests by dependency, not by name, and guard capped review rounds
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change adds or alters a contract between two modules (new required functions, names, flags, or outputs), every test that loads, stubs, mocks, or copies the provider module is a consumer of that contract and can break. Do not pick neighbouring tests by matching their subject or filename to the change. Before pushing, search the test tree for every reference to the changed module, including stubs, fixtures, and vendored copies, and run all of those tests. If you skip this, the full CI gate will find the breakage after you have already spent review budget.

When review is limited to a fixed number of rounds, protect each round:
1. Never wrap a review run in an outer timeout shorter than the reviewer's own internal bound. A killed or aborted review usually still counts as a round.
2. Before you start a round, confirm the head under review is the latest commit. Do not push new commits while a round is running. A round spent on a superseded head is a wasted round.
3. Batch fixes so each round reviews a complete, CI-green candidate. Run the dependency-derived test set and any cheap local CI equivalents first, so review rounds are not used to discover mechanical failures.

When approvals are bound to a specific commit and rounds are bound to a count, the two rules interact. Any change forced after the final round, even a trivial guard or config declaration, produces an unapprovable head. Treat this as a known contract:
- Plan to reach the last round with CI already green.
- If the process owner agrees, define an explicit lightweight path for CI-only or trivial fixes after the cap. Examples are a scoped delta approval or a size threshold, decided in advance rather than improvised.
- Otherwise, reserve at least one round for post-CI fixes.
