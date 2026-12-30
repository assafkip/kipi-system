---
id: ASK-3829-kimi-answers
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/bedrock_review.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/tests/test_kimi_box.py
  - q-system/.q-system/tests/test_worker_answers_findings.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_kimi_box.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worker_answers_findings.py
required_reviews: []
work_order: stated
new_files: []
run_step: "from the jobs' copy, the next refused review that Kimi repairs has its answer in the record from Kimi's own run"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T09:26:48Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A repair by Kimi ends with its answer recorded, by Kimi, in the same run. Kimi's box reads nothing of the jobs' copy, and the worker's prompt names the answer script there: on PR 1915 the answer was refused three times and a paid builder recorded it. 1. A build whose prompt names issue_findings.py gets its own copy of that script and of what it imports, in the box's own folder; the box reads and writes no place more than before. 2. That build's copy of the ticket's tree has a git of its own, so the repair can be committed there and the answer is taken in the same run; that git is thrown away with the box. 3. The worker's own check of the answers stays the one of the jobs' copy. 4. A builder that wrote down why it cannot answer is not started again for the same answer; the next builder is asked. Searched on origin/main: issue_findings.py, class Box, set-disposition, lend, sandbox; found: prd_road.py hands the path, bedrock_review.py holds the box, linear-worker.sh asks for the answers, issue_findings.py records them, prepush-approved-head.py uses the tree's copy, which other repositories do not have. Missing: a path the box lets Kimi read.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A repair by Kimi ends with its answer recorded, by Kimi, in the same run. Kimi's box reads nothing of the jobs' copy, and the worker's prompt names the answer script there: on PR 1915 the answer was refused three times and a paid builder recorded it. 1. A build whose prompt names issue_findings.py gets its own copy of that script and of what it imports, in the box's own folder; the box reads and writes no place more than before. 2. That build's copy of the ticket's tree has a git of its own, so the repair can be committed there and the answer is taken in the same run; that git is thrown away with the box. 3. The worker's own check of the answers stays the one of the jobs' copy. 4. A builder that wrote down why it cannot answer is not started again for the same answer; the next builder is asked. Searched on origin/main: issue_findings.py, class Box, set-disposition, lend, sandbox; found: prd_road.py hands the path, bedrock_review.py holds the box, linear-worker.sh asks for the answers, issue_findings.py records them, prepush-approved-head.py uses the tree's copy, which other repositories do not have. Missing: a path the box lets Kimi read.
Readers: Kimi, through fleet-run.sh build, linear-worker.sh road_answers reads the committed answers
Writers: issue_findings.py stays the one writer of the answers
Callers: q-system/.q-system/scripts/fleet-run.sh
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: The script is not lent; the test of the repair with the real box has to go red with Operation not permitted.
Live check: from the jobs' copy, the next refused review that Kimi repairs has its answer in the record from Kimi's own run

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T17:54:16Z
Reason: reopened from 84663a604ed2: main taken in at 1655bb53f settled a conflict in linear-worker.sh after the close

Before:
- allowed_files: ['q-system/.q-system/scripts/bedrock_review.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_kimi_box.py', 'q-system/.q-system/tests/test_worker_answers_findings.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_kimi_box.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worker_answers_findings.py']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/bedrock_review.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_kimi_box.py', 'q-system/.q-system/tests/test_worker_answers_findings.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_kimi_box.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worker_answers_findings.py']
- disallowed_files: []
