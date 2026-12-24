---
id: ASK-7206-caption-fallback
title: An empty caption answer falls back to the visible browser session
status: in-progress
priority: p1
parent_prd: linear:ASK-7206
allowed_files:
  - q-system/.q-system/scripts/browser_session.py
  - q-system/.q-system/tests/test_caption_visible_fallback.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_caption_visible_fallback.py.json
  - q-system/lessons/caption-apis-block-headless-calls-a-visible-browser-session-still-works.md
  - lesson-candidates/.processed.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_caption_visible_fallback.py
  - bash q-system/.q-system/scripts/test/test-lessons-provenance.sh
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_caption_visible_fallback.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_caption_visible_fallback.py.json
  - q-system/lessons/caption-apis-block-headless-calls-a-visible-browser-session-still-works.md
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_caption_visible_fallback.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7206 finding=linear-dor at=2026-12-24T17:04:14Z -->

# An empty caption answer falls back to the visible browser session

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7206`

## Acceptance

browser_session.py has fetch_with_visible_fallback, with the bytes of the project's copy, so the next fleet sync finds no difference to remove. 1. A direct answer with text and no error is returned, and no browser opens. 2. A direct answer that is empty, blank or refused is read through the visible session. 3. A visible read that fails returns its error.

## Work order

Outcome: browser_session.py has fetch_with_visible_fallback, with the bytes of the project's copy, so the next fleet sync finds no difference to remove. 1. A direct answer with text and no error is returned, and no browser opens. 2. A direct answer that is empty, blank or refused is read through the visible session. 3. A visible read that fails returns its error.
Readers: none yet: only its test calls the function, in either repo
Writers: none: the function writes nothing
Callers: test_caption_visible_fallback.py
Copies: kipi update carries browser_session.py into each instance
Deliberate break: Each of these must turn test_caption_visible_fallback.py red: an error is ignored when text came with it; an empty or blank body counts as an answer; the visible read's error is dropped.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_caption_visible_fallback.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] An empty caption answer falls back to the visible browser session
