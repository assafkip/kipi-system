---
id: ASK-3829-second-reader
title: An order that two readers approved can close
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/test_import_review.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_import_review.py
required_reviews: []
work_order: stated
new_files: []
run_step: "prd_road.py seal closes PR 1816, which two readers approved"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-28T20:01:49Z -->

# An order that two readers approved can close

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A pull request of normal risk that two readers read can be closed. The second reader's status, `risk: reviewer + second signal`, links no comment. import-review then looked only for a held approval below it, and a change of normal risk has none, so PR 1816 had two approvals and could not close. Now the first reader's newest linked word below it is imported: an approval, or a risk hold as before. A refusal there is refused.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A pull request of normal risk that two readers read can be closed. The second reader's status, `risk: reviewer + second signal`, links no comment. import-review then looked only for a held approval below it, and a change of normal risk has none, so PR 1816 had two approvals and could not close. Now the first reader's newest linked word below it is imported: an approval, or a risk hold as before. A refusal there is refused.
Readers: prd_road.py seal and every lane that closes an order
Writers: issue_runner.py import-review
Callers: plugins/kipi-dsse/scripts/prd_road.py
Copies: every instance's plugins/kipi-dsse, written by the fleet updater
Deliberate break: The success case is taken out of the search below the second signal; the test of PR 1816 has to go red.
Live check: prd_road.py seal closes PR 1816, which two readers approved

## Deliverables

<!-- Check each box when it ships. -->
- [ ] An order that two readers approved can close
