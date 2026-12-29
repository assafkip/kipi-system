---
id: ASK-3829-c3e-fake-name
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/tests/test_road_repairs_list.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
required_reviews: []
work_order: stated
new_files: []
run_step: "tell_fake() on the real head of the throwaway pull request 1896, with the sender replaced, names the check that was faked there"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T11:46:40Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The alert for a fake green names the check that was faked. It reads the descriptions of kipi/road-fake at the head. For verify and validate it says that name and that only a new push clears the hold. For kipi/road it keeps the advice to run road.yml with ask-open. Two fakes at one head are both named. Without an answer from GitHub no alert goes out with a guessed name: auto merge is off and the next hour asks again.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The alert for a fake green names the check that was faked. It reads the descriptions of kipi/road-fake at the head. For verify and validate it says that name and that only a new push clears the hold. For kipi/road it keeps the advice to run road.yml with ask-open. Two fakes at one head are both named. Without an answer from GitHub no alert goes out with a guessed name: auto merge is off and the next hour asks again.
Readers: tell_fake() reads the statuses kipi/road-fake that road-repair.py --look writes
Writers: one alert through slack-notify.sh, a Linear ticket for Sana
Callers: com.kipi.pr-owner.plist runs pr-owner.py --apply every hour
Copies: ~/.local/state/kipi/jobs/com.kipi.pr-owner/kipi-system, moved by kipi-job-pinned.sh
Deliberate break: the alert for a fake verify advises ask-open; that case has to go red.
Live check: tell_fake() on the real head of the throwaway pull request 1896, with the sender replaced, names the check that was faked there

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
