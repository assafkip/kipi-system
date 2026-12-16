---
id: duplicate-exactly-means-a-clean-copy-with-empty-data
kind: pattern
title: Duplicate the tool exactly means a clean copy with empty data, not a feature strip
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Asked to duplicate an investigations tool into a new repo "exactly, just without the investigations", an agent read "without the investigations" as removing the case feature and offered three feature-strip options. The founder rejected the menu: same exact tool, start from scratch for the investigative data. The point was a blank instance ready for a new client.

Rule: act on the literal ask. "Duplicate exactly" plus "start fresh" means copy the code verbatim and start with empty data: no existing cases, reports, exports, database, vault, assets or inbox samples, no .git or virtualenv, no personal local config; a fresh database, a fresh git history, and a requirements file if one is missing.

How to apply: do not offer a scope picker for a clone request. Do the copy, then mention any genuine consideration after it is done (for example, that the copy still carries the operator's own tooling).
