---
id: a-billing-blocked-image-api-is-not-a-blocked-image
kind: pattern
title: A billing-blocked image API is not a blocked image
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

When an image-generation REST API returns a quota or billing error (RESOURCE_EXHAUSTED, billing_hard_limit_reached), do not report images as blocked and do not propose a paid top-up as the only path. The consumer app tier bills separately from the API: the Gemini web app's image tool generated free when both REST APIs were billing-blocked.

How to apply: for content images try the browser surface first. The paid REST path is only worth it for fully headless generation, and that is spend, which is the founder's call.
