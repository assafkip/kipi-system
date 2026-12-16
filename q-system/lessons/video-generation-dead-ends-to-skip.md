---
id: video-generation-dead-ends-to-skip
kind: pattern
title: Video generation dead ends to skip: depleted prepaid APIs and retired endpoints
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

A launch video was built and approved in 2026-10. What still stands from it is the list of dead ends:
- Gemini image and video: prepaid credits depleted (HTTP 402).
- Sora 2 API: shut down 2026-09-24 (/v1/videos returns 404).
- brag-slim as the driver: verdict do not install.
The pipeline that worked: image stills, image-to-video through an Apify actor, screens pinned by tracking, type and timing in an HTML page captured with Playwright, the soundtrack synthesized around the real voice. A committed rebuild script re-renders from the committed inputs.
