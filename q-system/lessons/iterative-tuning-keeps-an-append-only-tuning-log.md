---
id: iterative-tuning-keeps-an-append-only-tuning-log
kind: methodology
title: Iterative tuning of one artifact keeps an append-only tuning log beside it
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Repeated rounds of founder feedback on the same artifact (audio mix, a design, copy, a model's output) that only produce per-round changes plus loose memory facts do not compound. Nothing records feedback, diagnosis, change and result together, so a later round retries what an earlier round already ruled out.

Rule: keep a canonical append-only TUNING-LOG.md next to the artifact with three parts: Current Best Config, Ruled Out, Iterations. Current Best Config holds the settled settings, updated each round. Ruled Out holds every approach that failed and why, so it is never retried. Iterations holds one dated entry per feedback round: the founder's words verbatim, then diagnosis, change, result and what was learned.

How to apply: reference the log from the artifact's runbook so the next session reads it before changing anything, and append to it after every feedback round, before the next change.
