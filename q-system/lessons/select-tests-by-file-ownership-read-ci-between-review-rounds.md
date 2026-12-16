---
id: select-tests-by-file-ownership-read-ci-between-review-rounds
kind: methodology
title: Select tests by file ownership, read CI between review rounds, and never trust a gate that runs the old code
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change goes through several review rounds before merge, three failure modes can combine so that a change is approved while its required checks are red.

1. Choose the tests to run by the files a change touches, not by the functions it touches.
A lean test policy (run only the test that owns the change plus nearby callers) is efficient, but 'owner' has to mean every test that depends on the changed file. Finding owners by function name only finds unit tests for that function. It misses tests that pin the file's content in other ways: contract tests that match output text or message formats, snapshot or golden-file tests, schema tests, and lint-style tests that read the source. How to apply it: keep a file-to-tests map, or find it by searching the test suite for references to the file's path, module, constants, and literal strings. Run every test that matches. If the map is ambiguous, run the wider set once before asking for review.

2. Read CI after every push, before starting the next review round.
Review rounds are expensive, and CI results arrive while a round is running. If you push and start the next round right away, a red check is found only at the end, and fixing it takes one more round. How to apply it: make 'all required checks green, or their failures triaged' a precondition for starting a review round. If a check fails, fold the fix into the work the current round already has to do. Do not treat CI as a final step after approval. Do not treat approval as done while the approved head commit has red checks.

3. A gate or tool that runs from a shared or deployed location runs the old code, not your branch.
If the change you are building is itself a gate, such as a reviewer, a merge check, or a policy bot, the copy that judges your PR is usually the version already deployed. That copy does not have your fix, so it can pass the very defect your change addresses. 'Fixed on the branch' is not 'deployed'. How to apply it: when you change your own gating infrastructure, check by hand what the new gate would enforce, such as required checks being green. Better still, run the gate from the branch under review in a dry-run mode against its own PR. Do not take a green result from the old gate as proof.

Checklist before calling a multi-round change approved: the test set covers every test that references the touched files, the approved head commit has all required checks green, and any gate you modified has been applied as it exists on the branch, not just as deployed.
