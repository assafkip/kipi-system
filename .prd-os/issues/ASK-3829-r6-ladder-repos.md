---
id: ASK-3829-r6-ladder-repos
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: open
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/launchd-health-check.py
  - q-system/.q-system/scripts/linear-route-decide.py
  - q-system/.q-system/scripts/test_launchd_health_check.py
  - q-system/.q-system/scripts/test/test_ladder_every_repo.py
  - q-system/canonical/decisions.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_every_repo.py
  - python3 q-system/.q-system/scripts/test_launchd_health_check.py
required_reviews: []
work_order: stated
run_step: "the scheduled cap-ladder run on main prints a line that names a repository with no dispatch row"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T03:26:10Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The fourth round reaches every repository. 1. cap-ladder.py targets() also returns every repository that has a review record under pr-reviews, with its dispatch row off or absent; the archived engagement stays out through pr-owner.py's archive guard, and a repository with no local path, no Linear project, or a capped change no rung can move gets a named line. 2. launchd-health-check.py alerts Sana once per state change when com.kipi.cap-ladder is disabled, paused or not loaded, and when a change that used up its reviews had no mover for 24 hours, also with the ladder off. 3. decisions.md no longer says the founder switched the cap job off outside Chief.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The fourth round reaches every repository. 1. cap-ladder.py targets() also returns every repository that has a review record under pr-reviews, with its dispatch row off or absent; the archived engagement stays out through pr-owner.py's archive guard, and a repository with no local path, no Linear project, or a capped change no rung can move gets a named line. 2. launchd-health-check.py alerts Sana once per state change when com.kipi.cap-ladder is disabled, paused or not loaded, and when a change that used up its reviews had no mover for 24 hours, also with the ladder off. 3. decisions.md no longer says the founder switched the cap job off outside Chief.
Readers: cap-ladder.py main() and refold(), launchd-health-check.py run(), linear-route-decide.py run()
Writers: pr-review-agent.sh writes the review records; launchd-health-check.py is the one writer of launchd-health-state.json
Callers: com.kipi.cap-ladder every 2 hours, com.kipi.launchd-health at 9:30 and 21:30
Copies: the pinned job checkouts of com.kipi.cap-ladder and com.kipi.launchd-health, moved by kipi-job-pinned.sh
Deliberate break: targets() reads only rows with dispatch.enabled again; the case with a refused record and no dispatch row has to go red.
Live check: the scheduled cap-ladder run on main prints a line that names a repository with no dispatch row

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
