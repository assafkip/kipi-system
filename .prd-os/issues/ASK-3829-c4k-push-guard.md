---
id: ASK-3829-c4k-push-guard
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - .github/workflows/ticket-passes.yml
  - .github/workflows/validate.yml
  - q-system/.q-system/requirements-verify.txt
  - lefthook.yml
  - q-system/.q-system/scripts/prepush-workflow-guard.py
  - q-system/.q-system/tests/test_prepush_workflow_guard.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_workflow_guard.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_approved_head.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/prepush-workflow-guard.py
  - q-system/.q-system/tests/test_prepush_workflow_guard.py
run_step: "after the merge, a real push of a throwaway branch with a job called kipi/road is refused on this Mac"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T10:39:42Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A push from this Mac that adds or changes a workflow which could post a required check's green is refused before it leaves: a new write right for statuses or checks, a new start for a file that has one, a job under the name of a check another file owns, a step that posts under such a name, or a file that cannot be read. An honest change of road.yml, verify.yml, validate.yml or the reviewer files goes through.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A push from this Mac that adds or changes a workflow which could post a required check's green is refused before it leaves: a new write right for statuses or checks, a new start for a file that has one, a job under the name of a check another file owns, a step that posts under such a name, or a file that cannot be read. An honest change of road.yml, verify.yml, validate.yml or the reviewer files goes through.
Readers: the session or worker whose push is refused reads the reason
Writers: none, it writes nothing
Callers: lefthook.yml pre-push, step workflow-guard
Copies: every instance's q-system scripts, written by the fleet updater; only the skeleton has road.yml
Deliberate break: The guard no longer compares job names; the jobs called verify and kipi/road have to go red.
Live check: after the merge, a real push of a throwaway branch with a job called kipi/road is refused on this Mac

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T10:46:03Z
Reason: Review round 1: PyYAML is declared where the hook's tests run in CI

Before:
- allowed_files: ['lefthook.yml', 'q-system/.q-system/scripts/prepush-workflow-guard.py', 'q-system/.q-system/tests/test_prepush_workflow_guard.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_workflow_guard.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_approved_head.py']
- disallowed_files: []
- run_step: after the merge, a real push of a throwaway branch with a job called kipi/road is refused on this Mac

After:
- allowed_files: ['.github/workflows/ticket-passes.yml', '.github/workflows/validate.yml', 'q-system/.q-system/requirements-verify.txt', 'lefthook.yml', 'q-system/.q-system/scripts/prepush-workflow-guard.py', 'q-system/.q-system/tests/test_prepush_workflow_guard.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_workflow_guard.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_approved_head.py']
- disallowed_files: []
- run_step: after the merge, a real push of a throwaway branch with a job called kipi/road is refused on this Mac
