---
id: ASK-3829-c4m-nightly-told
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - .github/workflows/gates.yml
  - q-system/.q-system/scripts/gates-red-filer.py
  - q-system/.q-system/tests/test_gates_red_filer.py
  - q-system/.q-system/tests/test_gates_workflow.py
  - q-system/.q-system/scripts/fleet-health-daily.py
  - q-system/.q-system/scripts/test/test-fleet-health-daily.py
  - q-system/.q-system/hold-label-consumers.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_red_filer.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_workflow.py
required_reviews: []
work_order: stated
new_files: []
run_step: "gh workflow run gates.yml on main, and the reporter that fits its end ran"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T11:48:27Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A nightly full run that is cancelled, timed out or loses a part is reported like a red one: one GitHub issue per streak through gates-red-filer.py, one comment on each later night. Such a night closes no open issue. A complete night in which a job used 75 percent or more of its limit says so in the same place, also when it is green. A wholly green night closes every open issue.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A nightly full run that is cancelled, timed out or loses a part is reported like a red one: one GitHub issue per streak through gates-red-filer.py, one comment on each later night. Such a night closes no open issue. A complete night in which a job used 75 percent or more of its limit says so in the same place, also when it is green. A wholly green night closes every open issue.
Readers: the gates-red detector in fleet-health-daily.py reads every open issue with the label
Writers: gates-red-filer.py is the only writer of those issues, called by report-red and report-green
Callers: gates.yml, jobs report-red and report-green
Copies: none: the workflow runs only in kipi-system
Deliberate break: A lost part no longer empties the list of checks that ran; the case that keeps issue 1802 open on a cancelled night has to go red.
Live check: gh workflow run gates.yml on main, and the reporter that fits its end ran

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T12:05:15Z
Reason: Review round 1: the reader of the issues and the clock table belong to the change

Before:
- allowed_files: ['.github/workflows/gates.yml', 'q-system/.q-system/scripts/gates-red-filer.py', 'q-system/.q-system/tests/test_gates_red_filer.py', 'q-system/.q-system/tests/test_gates_workflow.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_red_filer.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_workflow.py']
- disallowed_files: []
- run_step: gh workflow run gates.yml on main, and the reporter that fits its end ran

After:
- allowed_files: ['.github/workflows/gates.yml', 'q-system/.q-system/scripts/gates-red-filer.py', 'q-system/.q-system/tests/test_gates_red_filer.py', 'q-system/.q-system/tests/test_gates_workflow.py', 'q-system/.q-system/scripts/fleet-health-daily.py', 'q-system/.q-system/scripts/test/test-fleet-health-daily.py', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_red_filer.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_gates_workflow.py']
- disallowed_files: []
- run_step: gh workflow run gates.yml on main, and the reporter that fits its end ran
