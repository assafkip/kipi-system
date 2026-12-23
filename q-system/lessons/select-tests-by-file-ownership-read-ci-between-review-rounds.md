---
id: select-tests-by-file-ownership-read-ci-between-review-rounds
kind: methodology
title: Select tests by file ownership, read CI between review rounds, and remember self-hosting gates run the old code
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change goes through review rounds with a cap, three gaps can let an approved change land with failing required checks. Each has a cheap fix.

1. Pick the tests to run by file ownership, not only by symbol name.
A lean test policy often says to run 'the owning test file plus one neighbour that calls the changed function'. If you find the owner by the function name, you miss tests that pin the file as a whole: contract or snapshot tests that anchor literal text, message formats, public constants, or the file's structure. A file can have more than one owner.
- Before you edit, list every test that references the file. That includes tests that read its text or compare its output to fixed strings, not just tests that call its functions.
- Treat any test that asserts on literal output (comment templates, log or error messages, rendered text) as an owner of each file that produces that output.
- If the policy caps how many test files you run, count these text-pinning tests as part of the owner set. Do not let them compete with behavioural neighbours for the slot.

2. Read CI after every push, before you start the next review round.
When review rounds are expensive and capped, a red required check after an early push costs nothing if you fold its fix into the next round's changes. If you only notice it after the final approval, it costs an extra round past the cap.
- Make 'check the status of the required checks on the pushed head' a hard step between rounds. Wait for them to finish, or at least for the fast ones.
- Batch any CI failures with the reviewer's findings into one fix commit.
- Never treat approval as mergeable unless the checks on that exact head are green.

3. A change that adds or fixes a gate is not protected by that gate until the change is deployed.
If the gating tool (a reviewer bot, merge checker, or policy runner) runs from a shared or main-branch copy, it runs the old logic while it evaluates the change that fixes it. A fix that exists only on the branch is not in force. So the PR that adds 'don't approve while required checks are red' can itself be approved while red.
- When you change gating or review infrastructure, check by hand the exact condition the new gate would enforce.
- Better still, have the gate run from the branch under review, or run the branch's version as an extra check, when it changes itself.
- In root-cause analysis, separate 'fixed in code' from 'fixed in the deployed runner'.

General takeaway: test selection should follow every artifact that pins a file, not just its callers. Feedback loops like CI should be read at every iteration boundary, not at the end. Self-referential tooling needs a manual check until the new version is the one actually running.
