---
id: take-a-grandfather-baseline-at-merge-not-at-authoring
kind: pattern
title: Take a grandfather baseline at merge, not at authoring
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A grandfather baseline (hashes of live records that exist when a gate ships) goes stale between writing the PR and merging it: live records edited in between are ungated, and the first scheduled run files alerts nobody caused. A pin test on count or digest proves the baseline file did not change, not that it matches the population.

How to apply: for any gate that grandfathers live records, (1) record "re-take at merge" as a ship step, (2) run the gate's own scheduled report over the real registry immediately before merge and require FAIL 0, (3) if FAIL > 0 because of ungated drift, re-take the baseline and update the pin with the reason.
