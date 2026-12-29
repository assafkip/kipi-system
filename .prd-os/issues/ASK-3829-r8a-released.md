---
id: ASK-3829-r8a-released
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/test/test_ladder_project_pause.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_project_pause.py
required_reviews: []
work_order: stated
new_files: []
run_step: "a dry hand run for ASK-3829 names PR 1839 as released, and the next com.kipi.cap-ladder run still prints its ready line"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T08:29:50Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A hand run of cap-ladder.py (--issue ASK-n) works the capped change of a paused project when that ticket stands under only.released in the focus gate's focus.json with the founder's quoted words. The scheduled run never does, and a missing entry, an entry with no quote or a file that cannot be read keeps the ready line and spends nothing.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A hand run of cap-ladder.py (--issue ASK-n) works the capped change of a paused project when that ticket stands under only.released in the focus gate's focus.json with the founder's quoted words. The scheduled run never does, and a missing entry, an entry with no quote or a file that cannot be read keeps the ready line and spends nothing.
Readers: cap-ladder.py main() reads only.released of ~/.config/kipi/focus-gate/focus.json; no script read that key before
Writers: none in code: the lead session writes the entry with the founder's words
Callers: a person or session runs cap-ladder.py --issue ASK-n; com.kipi.cap-ladder runs without --issue and never takes this way
Copies: the pinned job checkout of com.kipi.cap-ladder, moved by kipi-job-pinned.sh
Deliberate break: the release counts without --issue; the scheduled-run case has to go red.
Live check: a dry hand run for ASK-3829 names PR 1839 as released, and the next com.kipi.cap-ladder run still prints its ready line

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
