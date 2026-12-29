---
id: ASK-3829-c4o-answers
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/commands/issue-closeout.md
  - plugins/kipi-dsse/scripts/issue_findings.py
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/same_fault.py
  - plugins/kipi-dsse/scripts/test_import_review.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - q-system/.q-system/scripts/prepush-approved-head.py
  - q-system/.q-system/tests/test_prepush_approved_head.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py -k 'answer or seal or decision or minors'
  - python3 -m pytest -q q-system/.q-system/tests/test_prepush_approved_head.py
required_reviews: []
work_order: stated
run_step: "a throwaway PR refused once, repaired and closed by pr-owner.py seal_an_order from another tree"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T12:50:26Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The answers to the findings of a refused review are committed with the repair, in .prd-os/reviews/<order>-answers.json, so every script that closes the order finds them, whatever tree it works in. The record holds the answer and a fingerprint of the finding, never the finding's text, because the repository is public. A finding without its own committed answer refuses the close and is named.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The answers to the findings of a refused review are committed with the repair, in .prd-os/reviews/<order>-answers.json, so every script that closes the order finds them, whatever tree it works in. The record holds the answer and a fingerprint of the finding, never the finding's text, because the repository is public. A finding without its own committed answer refuses the close and is named.
Readers: issue_runner.py import-review takes the answers at HEAD into the ledger; prepush-approved-head.py asks issue_findings.py which answers are missing; the reviewer sees the record in the diff
Writers: issue_findings.py set-disposition, the one writer
Callers: prd_road.py seal, started by pr-owner.py seal_an_order, lessons-daily.sh and cut-change.py
Copies: the marketplace clone of kipi-dsse, moved by its own update
Deliberate break: without the change the close from a second tree is refused with the answered findings named as undecided, as on PR 1894
Live check: a throwaway PR refused once, repaired and closed by pr-owner.py seal_an_order from another tree

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T13:15:18Z
Reason: test_import_review.py holds a test of the push gate that let an uncommitted answer through

Before:
- allowed_files: ['plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/prd_road.py', 'plugins/kipi-dsse/scripts/same_fault.py', 'plugins/kipi-dsse/scripts/test_prd_road.py', 'q-system/.q-system/scripts/prepush-approved-head.py', 'q-system/.q-system/tests/test_prepush_approved_head.py']
- required_checks: ["python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py -k 'answer or seal or decision or minors'", 'python3 -m pytest -q q-system/.q-system/tests/test_prepush_approved_head.py']
- disallowed_files: []
- run_step: a throwaway PR refused once, repaired and closed by pr-owner.py seal_an_order from another tree

After:
- allowed_files: ['plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/prd_road.py', 'plugins/kipi-dsse/scripts/same_fault.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/test_prd_road.py', 'q-system/.q-system/scripts/prepush-approved-head.py', 'q-system/.q-system/tests/test_prepush_approved_head.py']
- required_checks: ["python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py -k 'answer or seal or decision or minors'", 'python3 -m pytest -q q-system/.q-system/tests/test_prepush_approved_head.py']
- disallowed_files: []
- run_step: a throwaway PR refused once, repaired and closed by pr-owner.py seal_an_order from another tree

### 2026-12-29T13:45:02Z
Reason: the first read asked for a version above main and a word in the closeout document

Before:
- allowed_files: ['plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/prd_road.py', 'plugins/kipi-dsse/scripts/same_fault.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/test_prd_road.py', 'q-system/.q-system/scripts/prepush-approved-head.py', 'q-system/.q-system/tests/test_prepush_approved_head.py']
- required_checks: ["python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py -k 'answer or seal or decision or minors'", 'python3 -m pytest -q q-system/.q-system/tests/test_prepush_approved_head.py']
- disallowed_files: []
- run_step: a throwaway PR refused once, repaired and closed by pr-owner.py seal_an_order from another tree

After:
- allowed_files: ['plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/prd_road.py', 'plugins/kipi-dsse/scripts/same_fault.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/test_prd_road.py', 'q-system/.q-system/scripts/prepush-approved-head.py', 'q-system/.q-system/tests/test_prepush_approved_head.py']
- required_checks: ["python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py -k 'answer or seal or decision or minors'", 'python3 -m pytest -q q-system/.q-system/tests/test_prepush_approved_head.py']
- disallowed_files: []
- run_step: a throwaway PR refused once, repaired and closed by pr-owner.py seal_an_order from another tree
