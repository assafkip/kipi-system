---
id: when-edit-cannot-match-in-a-non-ascii-file-switch-to-a-script
kind: pattern
title: When an exact-string edit cannot match in a non-ASCII-heavy file, switch to a script edit
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

On a source file whose comments were full of non-ASCII punctuation (long dashes, arrows), the exact-string Edit tool reported "String to replace not found in file" for an old string copied verbatim from a Read, both for a whole function and for a two-line anchor. Plain grep reported the file as "Binary file matches", which is the tell. Re-reading and re-copying did not help.

Rule: do not spend a third retry on the same exact-string edit. After the second miss on such a file, fall back at once to a line-anchored script edit that works on the real bytes: read the lines as UTF-8, find the line by a short unique ASCII substring, assert the match count is one, insert or replace, write back as UTF-8.

How to apply: verify the change with grep in text mode (grep -a). Write new comments in those files in plain ASCII so later edits stay reliable.
