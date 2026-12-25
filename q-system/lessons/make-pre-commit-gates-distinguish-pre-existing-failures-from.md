---
id: make-pre-commit-gates-distinguish-pre-existing-failures-from
kind: methodology
title: Make pre-commit gates distinguish pre-existing failures from new ones, and never discard finished work on refusal
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: an automated pipeline (agents, bots, or CI-driven workers) produces finished changes, and a commit-time gate refuses them when checks fail. If the gate cannot tell "this change broke it" from "it was already broken," finished work gets thrown away and rebuilt repeatedly, paying full cost each time.

HOW TO APPLY:

1. Answer "is it red without the change?" before refusing.
   - On any failing check, re-run that exact check against the clean base revision with the same command and environment.
   - If it also fails on base, classify it as pre-existing. Do not block the change on it; record it and route it to whoever owns the base.
   - Only failures that are green on base and red with the change count as caused by the change.
   - Cache base results per base revision so the comparison is cheap.
   - If workers or humans already write notes like "this failure isn't mine, reproduced on clean base," turn that into a structured, machine-readable signal the gate consumes. Free-text comments nobody parses are wasted evidence.

2. Only gate on things the commit can change.
   - Audit every commit-time check for inputs outside the repository: sibling-repo checkouts, files from other projects, live network calls, external services, wall-clock time.
   - Move such checks out of the blocking gate, or make them hermetic by pinning, vendoring, mocking, or recording fixtures.
   - Rule of thumb: if a check can flip from green to red with no change to this repo, it must not be able to refuse a commit here.

3. Never discard finished work on refusal.
   - When a gate refuses a change, persist it in a durable, named, addressable form, such as a branch, patch file, or labeled stash keyed to the task ID, and record where it is.
   - On the next attempt for the same task, look for preserved work first and restore it before starting over. Then re-run only the gate, not the whole build.
   - Any "save" operation needs a matching "restore" code path, plus a test that exercises the round trip.
   - Monitor the number of preserved-but-unrestored artifacts per task. A rising count means work is being paid for repeatedly.

4. Make the gate's test selection reproducible in the full suite.
   - A full suite passing does not prove a subset will pass. Order- and grouping-dependent failures, such as shared state, fixtures, globals, or import side effects, appear only in certain combinations.
   - Run the gate's exact invocation, with the same file subset, ordering, and flags, in CI on the main branch, not just a periodic full run.
   - Add test-isolation checks, such as randomized ordering or running each file alone and in the gate's groupings, to surface hidden coupling.
   - When the full suite is green but the gate is red on the same revision, treat it as a test-isolation bug, not a change defect.

SIGNALS YOU NEED THIS: the same task being rebuilt several times; refusals citing tests unrelated to the diff; gates going red after unrelated upstream changes; "not my failure" notes piling up; preserved work accumulating without being reused.
