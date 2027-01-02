---
id: define-a-uniform-exit-contract-for-partial-input-failures
kind: methodology
title: Define a Uniform Exit Contract for Partial Input Failures
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: A requirement says something like "input that could not be read must be reported as not read" but never says what the run itself returns. Every component that reads that input then picks its own behavior: raise an error, log a note, return an empty result, hand a message to a downstream consumer, or exit 0. Reviews keep finding the gap, each fix patches only the one component the reviewer named, and the same objection comes back round after round. Partial failure ends up looking like success to schedulers and monitors.

Root causes to look for:
1. Implicit contract. The requirement describes what to say about the failure, not how the process signals it. Without one stated outcome rule, every implementer invents a local one.
2. Inventory by component, not by outcome. Teams list every reader and the source it reads, but never list every entry point together with its exit status for each failure case. A component list cannot answer "what does the caller see when half the input is missing?", so no test asks that question.

How to fix it:
1. Write the outcome contract once, as a rule that applies everywhere. Example: exit 0 only when every required input was read; one reserved non-zero code (for example a temp-failure or unavailable code) when any required input was not read; other non-zero codes when an unrelated failure also happened. Say which code wins when several conditions are true at once.
2. Enumerate entry points, not readers. Include every way the code can be started: scheduled jobs, polling loops, manual commands, check or dry-run modes, wrappers, and scripts that are present but not installed or are retired. Record for each whether it actually runs today and who invokes it.
3. Build an outcome matrix. Rows are entry points. Columns are the input scenarios: all read, part not read, nothing read. Fill in the current behavior and the required behavior for each cell. Cells where partial or total failure currently returns success are the defects.
4. Treat "not needed" as different from "not available". If a run needed no input this cycle, success may be correct even when the source is down, provided some other scheduled entry point is responsible for reporting the outage. Write that responsibility down.
5. Classify every quiet failure mode as "not read". This covers lookup failures, records missing their related context, half-read items, rate limits or quotas, a reader that could not start, and refused downstream actions caused by missing input.
6. Write one test per matrix cell that checks the exit status, not only the log text or the returned payload. Run the full matrix in CI so a fix to one entry point cannot silently leave the others behind.
7. In review, answer an objection by updating the contract and the matrix, not by patching the single example the reviewer cited. If a reviewer finds one inconsistent ending, assume every entry point is suspect until the matrix shows otherwise.

Heuristic: when the same review comment recurs across rounds, the missing artifact is usually a cross-cutting rule plus a table of outcomes, not another local fix.
