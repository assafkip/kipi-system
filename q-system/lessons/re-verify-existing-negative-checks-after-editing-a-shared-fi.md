---
id: re-verify-existing-negative-checks-after-editing-a-shared-fi
kind: methodology
title: Re-verify existing negative checks after editing a shared-fixture test file
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you add a test case to a file that already contains negative (fail-closed) checks, proving that your new case catches its own mutant is not enough. Insertions can silently change the state that later checks rely on, turning them into checks that pass for the wrong reason.

How to apply:

1. After adding or reordering a case, re-run every existing mutant or negative control in that file, not just the one for your change. For each negative check, break the behavior it guards and confirm the check still goes red. A negative check that stays green under its mutant no longer protects anything.

2. Treat a shared fixture with no per-case reset as an implicit ordering contract. Either reset or rebuild state per case so cases are independent, or state the order dependency explicitly, for example in a comment at the top of the file or an assertion that checks the precondition each later case expects. Inserting a case in the middle is the most natural edit and the one most likely to break this kind of file, so make the dependency visible where that edit happens.

3. When a review finding names one side of a defect class, fix the whole class. If a delimiter, escaping, or injection problem is reported on keys, check values, nested fields, and every other place the same serialization passes through. Write a test that feeds the problematic character (separator, newline, quote, and so on) into each position. Don't stop at the instance the reviewer happened to name.

4. Before you request re-review, add a short checklist step: run all mutants for the touched file, confirm fixture assumptions still hold, and expand each finding from its instance to its class. This prevents extra review rounds where each round uncovers the neighbor of the previous fix.
