---
id: measure-disk-and-instance-size-before-a-full-copy-dry-run
kind: pattern
title: Measure free disk and instance size before a full-copy dry run
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

An updater dry run that builds a disposable model by copying the whole instance needs as much free disk as the instance is big, nested repos included. On a near-full disk it dies creating the model, and retries cost an hour before anyone measures the size.

How to apply: measure free disk and the instance size before starting any updater run. For a small skeleton fix that must be live now and cannot take the full carry: confirm the instance file equals the skeleton's pre-fix blob, carry the files verbatim from the merged skeleton sha in a PR, then sync the running checkout's one file only if its hash equals pre-carry main, and assert the loaded copy's hash equals origin.
