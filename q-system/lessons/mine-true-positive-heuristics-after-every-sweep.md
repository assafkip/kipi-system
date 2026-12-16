---
id: mine-true-positive-heuristics-after-every-sweep
kind: methodology
title: Mine true-positive heuristics after every collection sweep
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A first collection sweep ran 67 queries. Many returned a full page of results with no true positive (generic deal phrases, every ordinary brand query), while a few features separated true positives almost cleanly (a hidden product row title, one marketplace link, one outbound host). Without a mining step the next sweep repeats the dead queries.

Rule: after every collection sweep, label the reviewed rows true positive or false positive per research question, run the heuristics miner over the labels, and narrow the next sweep's query set from what the true positives share. The next sweep is the holdout: a heuristic that fails on fresh items is dropped.

How to apply: leave borderline rows unlabeled. Never mine capture-only features (OCR text, QR codes), because only true positives get captured and the feature would leak the label. Record the kept, dropped and added queries as a dated amendment in the case's collection plan. Capture evidence the moment a row passes relevance, not after the whole sweep: live items vanish.
