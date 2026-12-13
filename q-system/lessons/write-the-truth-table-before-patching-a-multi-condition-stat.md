---
id: write-the-truth-table-before-patching-a-multi-condition-stat
kind: methodology
title: Write the Truth Table Before Patching a Multi-Condition State Machine
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: A component decides what to do based on several interacting inputs (for example: schedule type, current slot state, paused or active, first occurrence, resumed after a pause, device asleep, inside a grace window). Its expected behavior lives only in people's heads and in scattered conditionals. Each bug report names one combination. The fix makes that combination pass and quietly changes the outcome for others. Nothing turns red, because no test describes those other combinations.

How to fix it:
1. Enumerate the input dimensions explicitly. List every boolean or enum that influences the decision, and the values each can take.
2. Build the full cross-product as a table. Each row is one combination of inputs. Each row gets one expected output, such as fire now, skip, defer, or mark missed. Collapse rows only where an input provably does not matter, and write down why.
3. Treat empty cells as open design questions. Resolve each one with whoever owns the behavior. Do not guess in code.
4. Encode the table directly as a table-driven or parameterized test, with one case per row. The table is the contract. The implementation is just one way of satisfying it.
5. Require every future fix to start by locating the affected row or rows in the table. If the desired behavior changes, edit the expected value in the table first, then change the code. Any other row that flips is a visible regression, not a silent one.
6. When a new input dimension appears, extend the table and fill every new cell before merging.

Companion check: make sure the state can actually answer the questions the table asks. A common failure is a single 'last event' marker that a newer event overwrites. After that, a question like 'when did this specific slot last occur?' has no truthful answer, and the logic starts inferring or guessing. Audit each stored field against the decisions that depend on it. If a decision needs history for each item, store it for each item (for example, a record keyed by slot or occurrence), rather than one value that gets overwritten. Where information is genuinely unknown, represent it as unknown and make that a row in the truth table with its own defined behavior.

Signals you need this: fixes that keep reopening nearby bugs; reviewers unable to say what the component should do for a given combination; conditionals patched with special cases; and state fields whose meaning changes depending on what happened most recently.
