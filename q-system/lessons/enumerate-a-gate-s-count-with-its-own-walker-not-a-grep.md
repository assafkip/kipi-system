---
id: enumerate-a-gate-s-count-with-its-own-walker-not-a-grep
kind: pattern
title: Enumerate a gate's count with its own walker, not a grep
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

When a check fails with a count and no paths ("3 files"), do not substitute a grep for the same token. Copy the checker's own walker verbatim into a throwaway script and let it name the files. A grep over the same token once returned 48 files where the gate meant 3: each gate had its own root, directory exclusions, filename exclusions, extension filter and a case-sensitive regex.

How to apply:
- Read the gate first and copy its walk loop, exclusion sets and regex exactly. The exclusion sets are where the meaning lives.
- Give the replica a negative self-test: plant a matching file in each scope, assert it is named, remove it, assert the baseline returns.
- A gate that prints a count and not a file:line is itself a finding; capture it.
