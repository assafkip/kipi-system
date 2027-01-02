---
id: centralize-shared-detection-rules-and-verify-deferred-fixes-
kind: pattern
title: Centralize shared detection rules and verify deferred fixes before relying on them
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When several independent components each decide the same question (for example, 'what counts as a newly added item' between an old and new version of some text), they will drift apart. One may diff added lines while another counts occurrences, and a filtering or normalization rule may be applied in only one of them. Results then disagree on edge cases such as rewordings, moved text, or different input modes.

How to apply:
1. Inventory every place that answers the same semantic question. If there are N scanners and a special-case rule exists in only one, treat that as a defect, not a style issue.
2. Extract the rule into a single shared function in the lowest common dependency. Typically that is one function that computes the delta between the old and new input, plus one that normalizes the raw input into the form being scanned, taking any mode flags as parameters.
3. Make every caller delegate to that function and hold no detection logic of its own. Remove the duplicated logic rather than leaving it as a fallback.
4. Add shared test cases that cover the known edge cases (rewording, duplicates, reordering, alternate input modes) and run them against the shared function. Every caller then inherits the coverage.

When a review defers an issue to a planned future change (for example, 'this will be fixed when we update the dependency' or 'the upcoming refactor covers it'):
1. Treat the deferral as a hypothesis, not a fact.
2. Before you accept it, read the actual target code or version and confirm it handles the specific failing case. Better still, write a test that reproduces the issue and run it against the new version.
3. If the planned change does not fix it, reopen the item right away instead of carrying it forward. Fix it locally or upstream, or record it explicitly as accepted risk.
4. Close a deferred item only on evidence, such as a passing reproduction test, never because the planned work was completed.

This prevents issues that look 'handled elsewhere' from surviving several review rounds and using up the iteration budget.
