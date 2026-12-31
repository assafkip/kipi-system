---
id: ASK-3829-submodule
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/same_fault.py
  - plugins/kipi-dsse/scripts/test_same_fault.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_same_fault.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, the live copy takes the answer to a real finding in a project that has a submodule"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "nothing"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T19:48:31Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An accepted finding can be answered in a repo with a submodule, when main already has that submodule at the same commit; one that the branch adds or moves is refused as before.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An accepted finding can be answered in a repo with a submodule, when main already has that submodule at the same commit; one that the branch adds or moves is refused as before.
Readers: searched cannot look inside submodule, gitlink, ls-tree; found the refusal in same_fault.hits and its test for an added submodule; missing: a difference between a submodule of main and a new one
Writers: issue_findings.py set-disposition stays the one writer of an answer
Callers: issue_findings.py, and the triage and close of issue_runner.py
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; the projects get it with the daily sync
Deliberate break: without the comparison to main the new test goes red; with every submodule skipped it goes red too
Live check: after the merge, the live copy takes the answer to a real finding in a project that has a submodule

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
