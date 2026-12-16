---
id: a-research-input-is-not-evidence
kind: methodology
title: A source used to find leads is a research input, not evidence
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Asked to mine scam forums for example videos, an agent ran the forum permalinks through the evidence capture script. The first evidence id was spent on one, it came back walled because the forum serves headless browsers a CAPTCHA, the whole collection fail-stopped on a wall that never needed clearing, and two sessions produced capture options for a question that did not exist. The founder: we don't need rated screenshots of something used for research.

Rule: only the subject artifact, the thing the investigation is about, enters the evidence pipeline. The route is saved as a raw collection; the finding gets an evidence id. A research source gets no evidence folder, no evidence id, no capture and no archival citation.

How to apply: before calling the capture script on any URL, ask whether it is the finding or the route to the finding. The raw collection JSON is the right home for a route, and it is re-fetchable where a screenshot is not. If a research source later turns out to carry a finding on its own, that one item becomes a subject; the rest of its population stays a route.
