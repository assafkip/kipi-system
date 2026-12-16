---
id: a-paused-job-carries-its-resume-condition
kind: pattern
title: A paused job carries its resume condition; paused is not dead
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

A launchd job paused by a founder ruling is a staging state, not rot: do not propose retiring it and do not count not_loaded as a dead-job alarm. The pause names its resume condition, and "it starts again" is not meeting it.

Couplings travel with a resume: a lane documented as never resumed without its delivery watcher comes back with that watcher or not at all.

This note's own pause (a GTM persona's jobs, 2026-07-26) was superseded by the 2026-08-15 full stop and then by that product stopping; the standing part is the rule above.
