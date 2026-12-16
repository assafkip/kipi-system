---
id: pair-selective-ci-with-a-scheduled-full-run-on-the-main-bran
kind: methodology
title: Pair selective CI with a scheduled full run on the main branch
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: When CI only runs tests affected by a change (changed-files or dependency-graph selection), a test that breaks on the main branch can stay red unnoticed. Nothing fails loudly until some later, unrelated change happens to select that test. The author and reviewers of that change then inherit the breakage. They spend review rounds diagnosing and fixing a failure they did not cause, and an otherwise-approved change gets blocked.

How to prevent it:
1. Schedule a full, unselected test run against the main branch (nightly, or after every merge if affordable). It should fail loudly: page or notify the owning channel, and mark main as red on a visible status.
2. Give main-branch breakage a clear owner and a response target, so it is fixed or quarantined before others hit it. Don't leave it to whoever trips over it next.
3. Keep a known-failures list (quarantine) with linked tickets. Selective runs can then tell "pre-existing on main" apart from "introduced by this change".
4. In selective CI, when a selected test fails, automatically check whether it also fails on the base commit. If it does, label it as a pre-existing failure, not a regression from the change. Route it to the main-branch owner rather than the change author.
5. Track how often changes are blocked by pre-existing failures. A rising rate means the scheduled full run or the ownership loop is not working.

Rule of thumb: any optimization that skips tests needs a compensating full run that alerts. Otherwise the skipped tests' failures are deferred onto random future contributors.
