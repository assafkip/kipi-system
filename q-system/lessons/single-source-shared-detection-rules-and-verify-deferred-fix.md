---
id: single-source-shared-detection-rules-and-verify-deferred-fix
kind: methodology
title: Single-Source Shared Detection Rules and Verify Deferred Fixes Before Relying on Them
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two lessons that often travel together when a review stalls on lingering findings.

1. Define a shared rule once, then have every caller use it.
Warning sign: two or more components each decide the same question on their own, such as "is this content newly introduced?" One might diff added lines while another counts occurrences. A related filter, like how to pull the relevant text out of raw input, may exist in only one of them. That is the "N scanners, a filter on one" shape. The components will eventually disagree, and edge cases such as rewording, moved text, or duplicated text will act differently depending on which path runs.
How to fix it:
- Find the question each component answers and write it as one pure function in the shared or lowest-level module. For example: one function that takes old and new content and returns what was newly introduced, and one that normalizes raw input into the text to inspect.
- Make each caller a thin consumer that calls the shared functions and adds no detection logic of its own.
- Write tests for the shared function covering the hard cases: rewording, reordering, duplicates, and empty input. Do not test each caller separately.
- In review, flag any new code that re-implements part of the rule locally.

2. Treat "this will be fixed by the pending upgrade or sync" as a claim to check.
Warning sign: a reviewer downgrades a finding to nonblocking because an upcoming dependency update, re-vendor, or upstream merge will supposedly fix it. You do the update, close the item, and the defect is still there.
How to handle it:
- Before you accept a deferral, find the specific upstream change that fixes the issue and read it, or write a failing test for the exact scenario in the finding.
- After you pull the update, run that test. Close the finding only if the test passes.
- If upstream does not fix it, fix it locally, or contribute the fix upstream and track it, and say so in the review thread.
- Record which upstream revision you checked, so later readers know the claim was confirmed and not assumed.

Why it matters: duplicated rules and unchecked deferrals both let reviewers keep reopening the same finding, which wastes review rounds. Centralizing the rule removes the divergence, and verifying deferrals keeps a plan from being counted as a fix.
