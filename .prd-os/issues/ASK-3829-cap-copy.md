---
id: ASK-3829-cap-copy
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, the live copy approves the capped sync pull request of 1845 files without a model"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "nothing"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T17:43:50Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A sync pull request whose files are kipi-system's own bytes is approved past the round cap without a model read; every other pull request at the cap is refused as before.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A sync pull request whose files are kipi-system's own bytes is approved past the round cap without a model read; every other pull request at the cap is refused as before.
Readers: searched review cap reached, SEAT_PASS, carry_lane_why, SYNC_PREFIX; found the exact copy proof (carry_lane_why) and the light lane that already passes it over an old refusal, and cap-ladder.py that has no rung for a sync branch; missing: a way from the cap to that lane
Writers: pr-review-agent.sh stays the one writer of kipi/reviewer-approved; no new writer
Callers: pr-owner.py, review-redrive.py and a run by hand
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: with BLOCK allowed past the cap, or the cap as it was, the light lane test goes red
Live check: after the merge, the live copy approves the capped sync pull request of 1845 files without a model

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
