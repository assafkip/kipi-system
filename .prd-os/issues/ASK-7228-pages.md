---
id: ASK-7228-pages
title: One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away
status: in-progress
priority: p1
parent_prd: linear:ASK-7228
allowed_files:
  - plugins/kipi-core/.claude-plugin/plugin.json
  - plugins/kipi-core/reddit_arctic/pages.py
  - plugins/kipi-core/reddit_arctic/tests/test_pages.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-core/reddit_arctic/tests/test_pages.py
required_reviews: []
work_order: stated
new_files:
  - plugins/kipi-core/reddit_arctic/pages.py
  - plugins/kipi-core/reddit_arctic/tests/test_pages.py
run_step: "one live read of r/threatintel and r/OSINT through pages.posts returns posts"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7228 finding=linear-dor at=2026-12-27T22:16:27Z -->

# One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7228`

## Acceptance

One headless run reads the new posts of up to 20 rooms, and a morning is a few runs, not one a room. 1. The first room asked for brings its whole lane; the next rooms answer from disk for 20 minutes. 2. A room that failed keeps its own reason and is never an empty room; the others are not lost. 3. A room stops paging at the limit, the time asked for, or 8 pages, and a stop at the page bound says the answer is partial. 4. Each run writes one line with calls, credits and seconds, and the day stops at 100 runs or 1500 credits with that reason. Nothing calls this yet: the next part does.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One headless run reads the new posts of up to 20 rooms, and a morning is a few runs, not one a room. 1. The first room asked for brings its whole lane; the next rooms answer from disk for 20 minutes. 2. A room that failed keeps its own reason and is never an empty room; the others are not lost. 3. A room stops paging at the limit, the time asked for, or 8 pages, and a stop at the page bound says the answer is partial. 4. Each run writes one line with calls, credits and seconds, and the day stops at 100 runs or 1500 credits with that reason. Nothing calls this yet: the next part does.
Readers: reddit_arctic/transport.py and collector.py from the next part on
Writers: none found
Callers: none found
Copies: every instance's plugins/kipi-core, written by the fleet updater, the installed kipi-core plugin
Deliberate break: The check of the daily bound is taken away; the test of the bound has to go red.
Live check: one live read of r/threatintel and r/OSINT through pages.posts returns posts

## Deliverables

<!-- Check each box when it ships. -->
- [ ] One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away
