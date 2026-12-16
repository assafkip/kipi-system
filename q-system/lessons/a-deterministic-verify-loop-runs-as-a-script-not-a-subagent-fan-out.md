---
id: a-deterministic-verify-loop-runs-as-a-script-not-a-subagent-fan-out
kind: methodology
title: A deterministic verify loop runs as a script, not a subagent fan-out
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

An investigation verify loop (search results, dedupe, fetch, confirm, capture, build the row) was about to be fanned out to eight verify subagents at roughly 50K tokens each. Every step except the confirm read is cheap deterministic scripting.

Rule: run the search, dedupe, fetch, confirm, capture and row-build loop programmatically: one crawler run for the candidate content, pull the full dataset by API, confirm inline, then capture evidence and append rows with the existing scripts. Reach for a subagent only where the step needs open-ended judgment a script cannot do.

Walled items: a walled capture is dropped, not queued. When a capture renders a bot wall or login wall (a text check on the capture finds "performing security verification", "just a moment" or a Ray ID), drop that candidate and keep the sweep moving. Do not build a pending-capture queue or hand-drive a browser for walls. Only clean captures get rows.
