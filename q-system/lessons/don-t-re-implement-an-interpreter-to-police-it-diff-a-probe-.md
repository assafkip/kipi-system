---
id: don-t-re-implement-an-interpreter-to-police-it-diff-a-probe-
kind: methodology
title: Don't re-implement an interpreter to police it; diff a probe corpus before every fix round
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a guard decides whether some input is dangerous by re-implementing a slice of a complex interpreter's parser (a shell, a template engine, a query language) and then running a deny list over what that partial parser yields, every new syntax form you model is another place where your model and the real interpreter can disagree. They disagree in both directions: false blocks and missed blocks. Interpreters usually offer many ways to deliver text to an executing program, such as inline blocks, redirected strings, piped input, dynamic evaluation, variable expansion, and command strings built at run time. A partial model will always lag behind them. Patching one form at a time tends to oscillate: each fix shifts the boundary and quietly reopens cases that earlier fixes had closed.

How to approach it:
1. Before you extend a hand-rolled parser, ask whether the question can be answered without one. Options include enforcing at a lower layer (process, syscall, or device level), using the real interpreter's own parsing or dry-run facilities, sandboxing, or switching to an allow list that fails closed on anything you cannot parse confidently.
2. If you must keep a model, write down the delivery channels it covers and the ones it does not. Treat anything unrecognized as a deliberate decision, either deny or flag. Never let it pass through by accident.
3. Keep a probe corpus. It should be a table of inputs, each with its expected verdict, covering every delivery channel plus near-miss benign cases. Each round should add rows for the cases that reviewers raised.
4. Before pushing any revision, run the corpus against both the previous version and the candidate, then diff the verdicts. Every row that changed must be intentional. Any row that moved the wrong way blocks the push.
5. When review feedback prescribes a concrete edit, check it against the corpus diff before you implement it literally. A prescribed fix is a hypothesis, not a verified change. Report the measured row movements back to the reviewer.
6. If successive rounds keep changing the same component and the corpus shows regressions, stop patching. Revisit step 1, because repeated churn in one spot signals that the approach itself is wrong.
