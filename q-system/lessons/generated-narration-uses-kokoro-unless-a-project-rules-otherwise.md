---
id: generated-narration-uses-kokoro-unless-a-project-rules-otherwise
kind: pattern
title: Generated narration uses Kokoro unless a project ruling names another voice
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

From 2026-10-23, video narration is synthesized with Kokoro, the local open-weight TTS, not a paid TTS API; no spend gate is needed for it. Carry the project's voice rulings into the call: pronunciation fixes, the chosen voice, words per minute.

A project ruling can override it for that project (one video moved to a cloned voice on another vendor the next day). Whether the /say command is covered too is undecided; do not switch it silently.
