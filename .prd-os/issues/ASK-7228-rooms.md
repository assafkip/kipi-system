---
id: ASK-7228-rooms
title: One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away
status: in-progress
priority: p1
parent_prd: linear:ASK-7228
allowed_files:
  - plugins/kipi-core/.claude-plugin/plugin.json
  - plugins/kipi-core/reddit_arctic/__init__.py
  - plugins/kipi-core/reddit_arctic/collector.py
  - plugins/kipi-core/reddit_arctic/pages.py
  - plugins/kipi-core/reddit_arctic/tests/test_new_source.py
  - plugins/kipi-core/reddit_arctic/transport.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-core/reddit_arctic/tests/test_new_source.py plugins/kipi-core/reddit_arctic/tests/test_pages.py plugins/kipi-core/reddit_arctic/tests/test_transport.py plugins/kipi-core/reddit_arctic/tests/test_collector.py plugins/kipi-core/reddit_arctic/tests/test_transport_retry.py
required_reviews: []
work_order: stated
new_files:
  - plugins/kipi-core/reddit_arctic/tests/test_new_source.py
run_step: "collector.collect(['threatintel','OSINT','Scams','phishing']) returns more than 0 posts for each room"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7228 finding=linear-dor at=2026-12-27T22:55:27Z -->

# One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7228`

## Acceptance

Arctic Shift has answered nothing since 2026-12-21; rooms and searches come from the new source. 1. transport.fetch_posts, recent and the collector return posts of the last days for r/threatintel, r/OSINT, r/Scams and r/phishing, with mirror scrapecreators. 2. A search asks the provider's search and keeps only rows of the room asked for. 3. The public names and arguments stay, so callers change nothing. 4. A failed room raises or is reported with its reason; an empty room is a different answer. 5. The minor of the review of #1800, which is right: when the daily bound is reached part-way through a room, the rows already fetched are returned with the partial marker, they are not thrown away.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Arctic Shift has answered nothing since 2026-12-21; rooms and searches come from the new source. 1. transport.fetch_posts, recent and the collector return posts of the last days for r/threatintel, r/OSINT, r/Scams and r/phishing, with mirror scrapecreators. 2. A search asks the provider's search and keeps only rows of the room asked for. 3. The public names and arguments stay, so callers change nothing. 4. A failed room raises or is reported with its reason; an empty room is a different answer. 5. The minor of the review of #1800, which is right: when the daily bound is reached part-way through a room, the rows already fetched are returned with the partial marker, they are not thrown away.
Readers: every consumer imports reddit_arctic.transport or collector: chief's leads and cole, consulting's harvest, icp_mine, influencer_hourly, reddit_hourly, threat_signals and the podcast
Writers: none found
Callers: none found
Copies: every instance's plugins/kipi-core, written by the fleet updater, the installed kipi-core plugin
Deliberate break: A failed read is answered with an empty list; the test of the failed room has to go red.
Live check: collector.collect(['threatintel','OSINT','Scams','phishing']) returns more than 0 posts for each room

## Deliverables

<!-- Check each box when it ships. -->
- [ ] One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away
