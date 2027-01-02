---
id: road-04-built-search
title: The already-built search finds what the fleet already has
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - plugins/kipi-core/skills/improve/scripts/improve_ground.py
  - plugins/kipi-core/skills/improve/scripts/test_improve_ground.py
  - plugins/kipi-core/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-core/skills/improve/scripts/test_improve_ground.py
required_reviews: []
bypass_exempt: "It is a search that advises. It refuses nothing, so there is no gate to go around. The 12 known cases are the test."
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-6 at=2026-12-23T00:34:18Z -->

# The already-built search finds what the fleet already has

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: It finds at least 10 of the 12 known already-built cases (0 today) and wrongly hits at most 2 of 40 other tickets.

RUN step (the deployed path, output kept): From the pinned checkout, run `python3 plugins/kipi-core/skills/improve/scripts/improve_ground.py` with one known case and keep the file it names.

Linear ticket: ASK-3829. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] It reads the opening lines and function names of every fleet script
- [ ] It reads closed pull requests, and says so when that read failed
- [ ] A hit is advice in the work order and blocks nothing until the 10 of 12 is met
