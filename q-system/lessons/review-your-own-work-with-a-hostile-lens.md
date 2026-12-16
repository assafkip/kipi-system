---
id: review-your-own-work-with-a-hostile-lens
kind: methodology
title: Review your own work as a hostile senior staff engineer, not a polite reviewer
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

An agent reviewing its own code, drafts or designs defaults to generous: it lists nits and calls the work passable. Asked instead to review the same voice lint as "your own broken work, find why", the same agent found four critical gaps minutes after calling it fine: the lint ran only on file writes while chat output went unguarded, it held only negative rules, its path patterns were narrow, and its repetition regex caught only consecutive hits.

Rule: on any "is this good?" or "review your own work" request, switch the lens explicitly to a hostile senior staff engineer. Ask: when does this run, on what input, and what class of failure does it NOT see? Look for architectural mismatches between intent and implementation, not code quality.

How to apply: if the founder is asking, he suspects something is wrong; hunt harder. A long list ranked by severity beats a short list ranked by ego. For drafts, ask what the call-out reply would say about it.
