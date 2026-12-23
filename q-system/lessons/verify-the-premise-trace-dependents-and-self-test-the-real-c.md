---
id: verify-the-premise-trace-dependents-and-self-test-the-real-c
kind: methodology
title: Verify the premise, trace dependents, and self-test the real code path
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change takes several review rounds to settle, the cause is often in how the change was prepared, not in the code itself. Three habits prevent most of this.

1. Confirm the bug exists on the integration branch before you fix it. Shared or long-lived working copies drift, through uncommitted edits, stale checkouts, or local experiments. If you read state from one of them, you may 'discover' a divergence that only exists locally. Before you write a fix, a PR description, or a test claiming a defect exists, read the relevant files from the target branch directly. Use a clean worktree or read the file at the branch ref. Then reproduce the problem there. If the premise is wrong, the description and any test asserting the bug are wrong too, and a reviewer has to spend a round disproving them.

2. When you add a dependency, trace its effect on every consumer, including test fixtures. When one module starts importing another, anything that loads the first module alone can break. Test harnesses that copy, vendor, or sandbox individual files are especially exposed. Searching for callers of the changed functions by name is not enough. Also search for every place the changed file is referenced, copied, packaged, or loaded by path. Update those fixtures so they bring the new dependency along. Then run the full suite, not just the tests near the change.

3. Make self-tests and negative tests exercise the same code path as the real check. A guard test meant to prove 'the checker would catch X' must feed X through the actual checker function, with the same input shape and scope it uses in production. A test that calls a helper or pattern in isolation only proves the helper can match. It does not prove the checker applies it correctly. For example, a pattern that matches a crafted string tells you nothing about whether the scanner applies that pattern to whole files, every file, or the right files. Have the test call the real entry point. Also confirm the test fails when the checker is deliberately broken.

Quick checklist before requesting review:
- Is the premise reproduced on the target branch?
- Have all importers, loaders, and copying fixtures of the changed files been found and updated?
- Does every self-test drive the production entry point and fail when that entry point is broken?
