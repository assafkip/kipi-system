---
id: don-t-fix-a-text-classifier-by-growing-it-into-a-parser-diff
kind: methodology
title: Don't Fix a Text Classifier by Growing It Into a Parser; Diff Against the Old One First
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Situation: a guard (pre-execution hook, input filter, policy check) decides allow/deny by pattern-matching free-form text in an open language such as shell commands, SQL, or templates. It misclassifies something, and the obvious fix is to make its tokenizing smarter.

What goes wrong:
1. Each fix adds one lexer feature, such as quoting, escapes, special string forms, or heredocs. Each new feature then meets a construct it does not yet model, such as comments, line continuations, or arithmetic. Inputs the simpler version handled correctly start failing. The fixes never converge, because you are writing a partial parser for an open input set.
2. The tests only check the new behavior. Nothing checks that inputs the old classifier got right are still right, so regressions surface only when a reviewer happens to look for them.
3. The guard keeps a hard-deny contract even after a stronger, structural check exists elsewhere. So both false allows and false denies still count, and the text layer still owes full correctness over inputs it cannot fully understand.

How to handle it:
- **Recognize the shape.** If a fix to a text matcher means teaching it more grammar, stop. Treat that as a sign that you have reached the limit of text matching.
- **Move the check to where the input is structured.** Enforce it at the point where the real intent is visible, such as the executed process, the parsed AST, or the actual API call. Lessons from earlier root-cause analyses should be applied to every sibling fix in the same change, not only to the one they were written about.
- **Shrink the text layer's contract to match its role.** If it is now a fast first pass, make it advisory: warn, log, or escalate rather than deny. Or restrict it to a small, closed set of high-confidence patterns. Write the reduced contract down so no one assumes it is complete.
- **Write a differential oracle as the first test of any replacement.** Run the old and new classifiers over one shared corpus and report every disagreement. The corpus should include real historical inputs plus tricky constructs. Each disagreement must be explicitly accepted as an intended change or fixed. This test is cheap and catches regressions before review.
- **Keep the corpus.** Every input that ever caused a misclassification becomes a permanent regression case.

Rule of thumb: a matcher over an open language can be made useful, but never complete. Design the contract around that, and require any replacement to prove it is at least as correct as what it replaces.
