---
id: run-the-ci-invocation-not-the-default-one
kind: pattern
title: Run the CI invocation, not the default one
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A validator run with no arguments can print FAIL 0 while the form CI runs (phase and verbosity arguments) reports real failures. Arguments gate which checks execute, so a no-arg run is a different subset, not a quieter version of the same one.

How to apply:
- Before comparing a local run to CI, read the workflow file and copy the invocation verbatim, arguments included. "I ran the validator" is not "I ran what CI runs". If local is green and CI is red, suspect the command before the environment.
- A paginated API that truncates long fields is the wrong instrument for a predicate that reads those fields: every truncated record looks like a legitimate "no". Count truncation markers first and use the query the real code uses.
- Before quoting a suite baseline as evidence for a diff, check that the scope collects the files you touched.
