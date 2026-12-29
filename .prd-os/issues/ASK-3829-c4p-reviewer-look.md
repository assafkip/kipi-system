---
id: ASK-3829-c4p-reviewer-look
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/road-repair.py
  - q-system/.q-system/tests/test_road_repair.py
  - q-system/.q-system/hold-label-consumers.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_hold_label_consumers.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, main's look holds a throwaway draft PR that has a posted green and no review; the draft is closed, never merged"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T15:21:52Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The look in main's road.yml also finds a green kipi/reviewer-approved that no review stands behind: it holds an open pull request with a pending status of that name, and leaves kipi/road-fake on the commit, also after a merge. A review counts when the reviewer's own login posted the green and it leads, directly, through a carry or through a second reader, to an approving comment that is not older than the commit. Real ones stay untouched, the light lane too.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The look in main's road.yml also finds a green kipi/reviewer-approved that no review stands behind: it holds an open pull request with a pending status of that name, and leaves kipi/road-fake on the commit, also after a merge. A review counts when the reviewer's own login posted the green and it leads, directly, through a carry or through a second reader, to an approving comment that is not older than the commit. Real ones stay untouched, the light lane too.
Readers: GitHub's protection of main reads the pending status, pr-owner.py reads kipi/road-fake
Writers: road.yml, job look, writes kipi/reviewer-approved as pending and kipi/road-fake
Callers: .github/workflows/road.yml, job look
Copies: every instance's q-system scripts, written by the fleet updater; only the skeleton has road.yml
Deliberate break: The look no longer asks who posted the green; the one that a job posted beside a real comment has to go red.
Live check: after the merge, main's look holds a throwaway draft PR that has a posted green and no review; the draft is closed, never merged

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T15:51:17Z
Reason: The look's 2 hour window is a clock, and test_hold_label_consumers.py asks for its row in the register.

Before:
- allowed_files: ['q-system/.q-system/scripts/road-repair.py', 'q-system/.q-system/tests/test_road_repair.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py']
- disallowed_files: []
- run_step: after the merge, main's look holds a throwaway draft PR that has a posted green and no review; the draft is closed, never merged

After:
- allowed_files: ['q-system/.q-system/scripts/road-repair.py', 'q-system/.q-system/tests/test_road_repair.py', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_hold_label_consumers.py']
- disallowed_files: []
- run_step: after the merge, main's look holds a throwaway draft PR that has a posted green and no review; the draft is closed, never merged
