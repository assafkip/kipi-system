---
id: the-research-bot-keeps-only-urls-it-opened
kind: pattern
title: The research bot keeps only URLs it opened this run, and answers first
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

The chat research bot takes a ticket id or a question and replies answer first: a plain paragraph, then "reply here for the sources". Founder: "I want an answer, and then if I want more information, I'll ask."

Citation law in code: a finding stays only if its URL came back from this run's tool calls or an earlier round in the same thread kept it; a never-opened URL is dropped, and zero kept findings is a refusal line. It runs web-only: repo read plus untrusted pages plus fetch is a leak path. Numbers in answers are not checked yet; verify live in the channel, the suite missed live defects.
