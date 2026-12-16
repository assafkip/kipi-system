---
id: a-word-based-nothing-new-filter-drops-real-news
kind: pattern
title: A word-based 'nothing new' filter drops real news
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A check that drops a follow-up as "says nothing new" by comparing words always drops real news. News reuses the words of the promise it fulfils ("Waiting on CI." then "CI is done."), flips up and down, answers its own question, and a non-Latin script is invisible to a Latin word regex. Three tuning rounds each found the next class of wrong drop.

How to apply:
- Default to keep. A wrong drop is silent; a wrong keep costs one message.
- Ship only drops text can prove: every sentence is closed-class words with no number or link, or a verbatim repeat.
- When the filler has a known source, filter by that trigger, not by the words. Pin the residual in a test and record every drop where it can be measured.
- When the same failure class returns twice, stop tuning and name the root cause.
