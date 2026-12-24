---
id: check-free-disk-space-before-each-test-run-and-commit
kind: pattern
title: Check free disk space before each test run and commit
date: 2026-11-12
held_by: q-system/.q-system/tests/test_disk_floor_before_tests_and_commits_ask_7654.py
---

Free disk can fall while a run is in progress. A test or a commit that starts
with only a little space left can fail partway through, and the failure looks
like a broken test or a refused commit rather than a full disk.

Measure free disk space before each test run and before each commit. Under the
floor, a test run waits: free space first. A commit still goes through, with the
reading shown, because a committed tree is one that can be freed. Do not read a
test failure or a commit failure as a code problem until the disk reading rules
that out.
