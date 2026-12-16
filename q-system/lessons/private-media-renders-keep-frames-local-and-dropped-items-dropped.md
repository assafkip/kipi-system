---
id: private-media-renders-keep-frames-local-and-dropped-items-dropped
kind: pattern
title: A private-media render keeps its frames local, and a dropped element stays dropped
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

RULE-2026-12-16-F2-PRIVATEMEDIA. When rendering a video from someone's private photos, pass `--describe false` to `hyperframes snapshot`: by default it sends frames to Gemini for description whenever GEMINI_API_KEY is set, which ships private images to a vendor. Keep timing and ordering in scripts (capture date from EXIF, a flagged draft order for undated photos), not model arithmetic.

When the founder drops an element of a deliverable ("forget the songs"), it stays dropped: do not re-raise it in later rounds or status reports.
