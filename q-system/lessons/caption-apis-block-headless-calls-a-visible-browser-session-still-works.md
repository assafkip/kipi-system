---
id: caption-apis-block-headless-calls-a-visible-browser-session-still-works
kind: pattern
title: Caption APIs block headless calls, a visible browser session still works
date: 2026-12-21
held_by: q-system/.q-system/tests/test_caption_visible_fallback.py
---

When a site's caption or subtitle endpoint starts returning empty bodies or rate-limit errors, do not treat headless automation as the next rung. Treat the visible, rendered browser session as the fallback.

How to apply:
1. Treat an HTTP success with an empty body as a failure, not a success.
2. Try the cheap direct call first and count successful non-empty answers.
3. When the direct call is empty or rate limited, read the same URL through a real visible browser profile.
4. Keep the parsing identical across routes so the fallback cannot change the output shape.
5. Budget for the slow route: it takes several UI steps per item, so use it for the remaining dozens, not bulk collection.
6. Stay on public pages. If the content needs a login, use a sanctioned route instead of automating a credentialed session.

Why it works: caption blocks often key on automated clients and headless fingerprints, while the same public page still loads for an ordinary visible session.