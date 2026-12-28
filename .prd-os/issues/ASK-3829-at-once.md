---
id: ASK-3829-at-once
title: The side-by-side test waits for three starts, not for the clock
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/test/test_cap_ladder_reads_at_once.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_reads_at_once.py
required_reviews: []
work_order: diff
new_files: []
deliverables_count: 1
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-28T21:15:02Z -->

# The side-by-side test waits for three starts, not for the clock

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

In the case that wants three reviews at once, a stand-in review holds until three have started, 20 s at most. A ladder that reads one by one still fails. No other case changes.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

built from the diff, readers/writers/callers/copies not stated.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The side-by-side test waits for three starts, not for the clock
