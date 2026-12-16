---
id: verify-the-premise-trace-new-dependencies-and-self-test-the-
kind: methodology
title: Verify the premise, trace new dependencies, and self-test the real code path before review
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a small change keeps bouncing through review, the cause is often in how the change was justified and tested, not in the code. Three habits prevent most of these loops.

1. Establish the bug against the canonical baseline, not your local working copy. Shared or long-lived checkouts often hold uncommitted or stale edits. A divergence you see there may not exist on the main branch. Before you write a PR description or a regression test that asserts a defect, reproduce it on a clean checkout of the target branch, for example by checking out the remote head or diffing against it. If several copies of the same data or logic are supposed to agree, compare them at that baseline. Otherwise the reviewer ends up disproving your premise, and that costs a full round.

2. When you add a dependency, trace who consumes the changed artifact, not only who calls the changed functions. Making a module import a sibling changes how that module can be loaded. Any test, fixture, packaging step, or tool that copies, vendors, or isolates the module on its own will now break. Searching for call sites of the modified functions misses these cases. Also search for references to the file or module itself: fixtures that copy it, sandboxes that load it in isolation, build manifests, and deployment lists. Update each of them, or confirm it still works.

3. A negative self-test must exercise the same code path as the real check. If you add a guard and prove it with a self-test, that test should call the same scanning or validation function the production assertion uses, run against a planted violation. Testing a copied pattern or a re-implemented snippet only shows that the pattern can match in principle. It does not show that the real routine applies it to the right inputs, at the right scope (for example, whole files versus lines), with the right preprocessing. Drive the actual entry point and confirm that it fails on the planted bad input.

Pre-review checklist: (a) the defect reproduces on a clean baseline; (b) every consumer of each changed file or module has been checked, including fixtures that copy it; (c) every self-test calls the production check, not a copy of its logic.
