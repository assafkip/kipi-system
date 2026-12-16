---
id: a-port-parity-flip-is-a-build-until-diffed-against-the-original
kind: methodology
title: A port's "already built, verify and flip" row is a build until diffed against the original
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A parity triage of a ported web app labelled several surfaces "already built, verify and flip" after reading the port's code. For the enrich page that was wrong: an over-claim review showed the port was a reduced copy, missing the stats header, the per-provider metadata cards, key show and clear, the per-provider run controls, the recent-runs table and the run-detail modal. The port rendered the happy-path core; the original had the full surface. A code read of the port cannot see what the port never had.

Rule: never flip a parity row to faithful on a triage code read of the port. Diff every remaining surface against the original template side by side, and run the per-surface over-claim review; trust what it finds. Expect builds, not flips, and budget scope that way.

How to apply: genuine client and server divergences (a server-only concept the client cannot replicate, such as metered cost on a bring-your-own-key client) are a separate class: record them as out of scope with the founder's signoff, and build everything else one to one.
