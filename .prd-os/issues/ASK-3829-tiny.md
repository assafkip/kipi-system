---
id: ASK-3829-tiny
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/test_import_review.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/scripts/test_run_receipt.py
disallowed_files:
  - **/prd_split.py
  - **/issue_findings.py
  - **/check_budget.py
  - **/test_size_class_depth.py
  - **/linear-worker.sh
  - **/converge.sh
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_run_receipt.py
required_reviews: []
work_order: diff
new_files: []
deliverables_count: 1
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-28T19:55:13Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

`import-review` in `plugins/kipi-dsse/scripts/issue_runner.py` records an approval line of the form "carried from <ref>" with approval type `carried`, instead of rejecting it and failing the close. Nothing else in the approval parser changes.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

built from the diff, readers/writers/callers/copies not stated.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
