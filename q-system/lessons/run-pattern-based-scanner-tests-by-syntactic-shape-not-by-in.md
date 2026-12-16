---
id: run-pattern-based-scanner-tests-by-syntactic-shape-not-by-in
kind: methodology
title: Run pattern-based scanner tests by syntactic shape, not by intent
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change is validated with a minimal test set (e.g., only the directly required test plus mutation checks), engineers often decide which additional guard tests are relevant based on what the change is *meant* to do. This misses static scanners and policy tests that match on syntactic shape rather than semantics. A scanner that flags, for example, a particular command-line flag inside subprocess argument lists will fire on any new subprocess invocation containing that literal token, regardless of whether the code actually does the thing the scanner is designed to prevent.

Consequence: the change passes review, then CI fails on the scanner, and the fix needs an extra review cycle. If review rounds are capped, that late repair can be blocked even though the original change was already approved.

How to avoid it:
1. Keep an inventory of scanner-style tests (lint rules, forbidden-pattern checks, policy greps), and for each one record the literal surface patterns it matches, not just its purpose.
2. When choosing the minimal test set, select neighbouring tests by surface overlap. If the diff introduces any token, call shape, or construct that a scanner matches (such as new subprocess argv, specific flags, or particular imports), that scanner is in scope even if the change's intent is unrelated.
3. Treat "adds a new external command invocation" as an automatic trigger for running every argv/command-shape scanner.
4. Run these cheap scanners before the first review request, not after. They are fast, and catching them early avoids spending review rounds on mechanical fixes.
5. If a scanner hit turns out to be a false positive, resolve it explicitly (restructure the call, or use an allowlist with a justification) within the same review round. Don't defer it.
6. Where review rounds are capped, reserve headroom or define a lightweight path for CI-only mechanical repairs so an approved change isn't stranded.
