---
id: budget-review-rounds-verify-claims-before-writing-them-and-e
kind: methodology
title: Budget review rounds: verify claims before writing them and expect each fix to attract new findings
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change goes through a capped number of review rounds, and any new push invalidates the existing approval, a trivial follow-up fix after the final round can strand an otherwise finished change. The code is done, but the approval no longer applies to the new head, so the merge is blocked until a new review budget is opened.

Why it happens:
- Each round reviews the code added in the previous round. A fix for one finding often introduces a new surface: a changed exit path, a sibling code path with the same defect, a comment describing the new behavior. Findings stop shrinking even though every one of them gets fixed.
- Scope grows during review. When a reviewer spots the same defect in a twin code path, fixing it in the same change expands what later rounds must examine.
- Prose claims attract findings too. Comments that state what a timeout, bound or guarantee covers, written without checking, can take several rounds to get right. A common example is assuming a timer bounds child processes it does not actually reach.

How to avoid it:
1. Treat the round cap as a budget. Before each push, ask whether the change could create a new finding. If it is the last round, ship only changes the reviewer has already effectively accepted.
2. Verify behavioral claims before putting them in comments or descriptions. Measure or test what a timeout, retry or bound actually covers, including grandchild processes, signals and edge exits. Otherwise state the claim narrowly.
3. When a twin defect turns up mid-review, decide on purpose whether to fix it in this change or split it into a separate change with its own review budget. Do not let it ride along by default.
4. Self-review the delta of each round with fresh eyes, as the reviewer will: new exit codes, new branches, and every comment touched.
5. Know your recovery path ahead of time. If a non-functional nit lands after the final round, have a standard way to carry the finished head into a successor change with a fresh budget, so the only thing left to review is the small delta. Do not try to argue past the cap.
6. When follow-up items get resolved inside the change, close the tracked spillover entries so nothing is duplicated later.

Signal to watch: if findings per round are not dropping toward zero, or each round's findings sit in code the previous round added, stop and reconsider the scope rather than iterating fix-by-fix.
