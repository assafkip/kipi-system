---
id: ASK-3829-c4e-wayin
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - .github/workflows/road.yml
  - .github/workflows/verify.yml
  - q-system/.q-system/road-files.json
  - q-system/.q-system/scripts/road-repair.py
  - q-system/.q-system/tests/test_road_repair.py
  - q-system/.q-system/tests/test_road_reverify.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py
  - python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_ci_workflows.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_reverify.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, a throwaway pull request with a small repair of a road file and a red-then-green test gets the answer, and one with a file outside the list gets none; both closed, never merged"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T05:43:15Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A fault in the order runner on the Mac cannot lock main once it requires kipi/road, and nothing is switched on. 1. When the judge is right and says WAITING, a pull request passes without a closed order only if every changed file is a listed road or runner file, it changes no workflow, and it adds or changes a test that is red on main and green on the merge. 2. GitHub measures red and green in the pull request's own run, a job without write rights that uses main's copy of the script; the judge reads the result from GitHub's run record of the same head, branch and repository, never from a status, a check run or a file. 3. A branch that ever had a second pull request or another base, a fork, an unfinished run and an answer that is not there are refused. 4. It says REPAIR and WITHOUT A CLOSED ORDER, and leaves kipi/road-repair before the green; without that record it stays waiting.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A fault in the order runner on the Mac cannot lock main once it requires kipi/road, and nothing is switched on. 1. When the judge is right and says WAITING, a pull request passes without a closed order only if every changed file is a listed road or runner file, it changes no workflow, and it adds or changes a test that is red on main and green on the merge. 2. GitHub measures red and green in the pull request's own run, a job without write rights that uses main's copy of the script; the judge reads the result from GitHub's run record of the same head, branch and repository, never from a status, a check run or a file. 3. A branch that ever had a second pull request or another base, a fork, an unfinished run and an answer that is not there are refused. 4. It says REPAIR and WITHOUT A CLOSED ORDER, and leaves kipi/road-repair before the green; without that record it stays waiting.
Readers: GitHub's branch protection, after the switch, pr-owner.py lists kipi/road-repair in road-repairs.jsonl
Writers: road.yml writes kipi/road or kipi/road-report, and kipi/road-repair, verify.yml's job road way-in writes nothing, its step result is the answer
Callers: .github/workflows/road.yml, .github/workflows/verify.yml
Copies: every instance's q-system scripts, written by the fleet updater; only the skeleton has road.yml
Deliberate break: The judge no longer asks whether the branch had another pull request or another base; those three cases have to go red.
Live check: after the merge, a throwaway pull request with a small repair of a road file and a red-then-green test gets the answer, and one with a file outside the list gets none; both closed, never merged

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T06:36:59Z
Reason: test_road_reverify.py runs every step of verify.yml it finds, and the new job road way-in has a worktree step of its own. The test now reads the job verify only; its assertions are unchanged.

Before:
- allowed_files: ['.github/workflows/road.yml', '.github/workflows/verify.yml', 'q-system/.q-system/road-files.json', 'q-system/.q-system/scripts/road-repair.py', 'q-system/.q-system/tests/test_road_repair.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py', 'python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_ci_workflows.py']
- disallowed_files: []
- run_step: after the merge, a throwaway pull request with a small repair of a road file and a red-then-green test gets the answer, and one with a file outside the list gets none; both closed, never merged

After:
- allowed_files: ['.github/workflows/road.yml', '.github/workflows/verify.yml', 'q-system/.q-system/road-files.json', 'q-system/.q-system/scripts/road-repair.py', 'q-system/.q-system/tests/test_road_repair.py', 'q-system/.q-system/tests/test_road_reverify.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repair.py', 'python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_ci_workflows.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_reverify.py']
- disallowed_files: []
- run_step: after the merge, a throwaway pull request with a small repair of a road file and a red-then-green test gets the answer, and one with a file outside the list gets none; both closed, never merged
