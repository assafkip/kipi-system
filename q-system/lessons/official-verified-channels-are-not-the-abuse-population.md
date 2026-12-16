---
id: official-verified-channels-are-not-the-abuse-population
kind: methodology
title: Official verified channels are outside the abuse population and are not a control
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A finding argued that a self-hosted redirect hop was unremarkable because two large news publishers used one too. DNS said otherwise: both publisher short domains resolved to a third-party branded shortener pointing at their own articles, while the abuse instance was self-hosted with no CNAME to any link platform, pointing at a third party's monetized destination. Two different mechanisms. The founder's read came before any check: legitimate channels are much bigger, they are the official channels, and they are not what we look for.

Rule: filter official and verified brand channels out of any abuse collection population up front. Do not collect them, do not count them in a denominator, and do not reach for them as a control group.

How to apply: if a comparison to legitimate practice is genuinely needed, run the same instrument on both sides. A control examined with a weaker instrument than the subject is not a control: the CNAME check that classified the subject was never pointed at the comparison, and one call would have collapsed it.
