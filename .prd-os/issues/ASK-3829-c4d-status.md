---
id: ASK-3829-c4d-status
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - .github/workflows/road.yml
  - q-system/.q-system/scripts/road-repair.py
  - q-system/.q-system/scripts/spec-merge-gate.py
  - q-system/.q-system/scripts/merge-bypass-gate.py
  - q-system/.q-system/scripts/approved_waits.py
  - q-system/.q-system/scripts/pr-progress-watch.sh
  - q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - q-system/.q-system/tests/test_road_repair.py
  - q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
  - q-system/.q-system/tests/test_road_wait_is_not_ci.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py
  - python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_wait_is_not_ci.py
required_reviews: []
work_order: stated
new_files: []
run_step: "the button with what=ask-open answers every open pull request on kipi/road-report as before, and a merge of a green pull request still passes the gate"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T05:13:23Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The road judge answers in the form GitHub counts once main requires kipi/road, and nothing is switched on. 1. kipi/road goes out as a commit status, success or pending, never as a check run; every other name stays a check run. 2. A waiting judge writes pending over an older green on the same head. 3. The merge gate accepts, for a check that main pins to GitHub Actions, a status only when the newest one of that name comes from github-actions[bot] and says success; a newer fake, a newer pending and a list that GitHub does not show are refused. 4. The two scripts that name the open work order as what a pull request waits for know the status form too.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The road judge answers in the form GitHub counts once main requires kipi/road, and nothing is switched on. 1. kipi/road goes out as a commit status, success or pending, never as a check run; every other name stays a check run. 2. A waiting judge writes pending over an older green on the same head. 3. The merge gate accepts, for a check that main pins to GitHub Actions, a status only when the newest one of that name comes from github-actions[bot] and says success; a newer fake, a newer pending and a list that GitHub does not show are refused. 4. The two scripts that name the open work order as what a pull request waits for know the status form too.
Readers: GitHub's branch protection, after the switch, merge-bypass-gate.py, approved_waits.py, pr-progress-watch.sh
Writers: road.yml writes the status kipi/road or the check run kipi/road-report, and the check run kipi/road-repair
Callers: .github/workflows/road.yml
Copies: every instance's q-system scripts, written by the fleet updater
Deliberate break: The merge gate takes any status of the name as enough, whoever posted it; the cases with the Mac's login have to go red.
Live check: the button with what=ask-open answers every open pull request on kipi/road-report as before, and a merge of a green pull request still passes the gate

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
