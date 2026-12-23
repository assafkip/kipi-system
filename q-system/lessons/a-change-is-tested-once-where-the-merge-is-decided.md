---
id: a-change-is-tested-once-where-the-merge-is-decided
kind: pattern
title: A change is tested once, where the merge is decided
date: 2026-12-23
held_by: q-system/.q-system/tests/test_tests_on_github.py
---

A one-line change ran its tests at the commit, at the push and again on the pull request: 8, 5.5 and 25 minutes. The last run found two failures the first two had not. Eight commits waited in line for one machine at the same time.

How to apply:
- Run the tests at the one place that can stop the merge. On a pull request that is the required check.
- Keep at the commit what takes seconds and what cannot be undone after a push: secrets, blocked files, names, syntax.
- Move a test out of the commit only when the required check runs that same test. Read which checks are required from the host, never from memory.
- When the host does not answer, or the branch has no required check, run the tests locally.
- A test the host cannot run stays with the commit that touches it.
