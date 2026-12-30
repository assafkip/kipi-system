---
id: ASK-3829-kinds-close
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/check_budget.py
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_import_review.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/test_change_size.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_import_review.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py
required_reviews: []
work_order: stated
new_files: []
run_step: "two real page changes of the consulting site go from order to closed order on a copy, with no model read"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T20:05:34Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A change of page look, content, data or notes closes its order without a model read. Today the light lane approves such a change, and then the close refuses that approval and asks for one full read. 1. issue_runner.py import-review takes the light approval when the files of the change are of a kind with 0 reads; for every other kind it refuses as before. The kind comes from the files, never from the words of the status. The receipt says that no model read it. 2. prd_road.py names the light review for such a change. 3. check_budget.py asks change-size.py for the kind. 4. The two findings of PR 1951: a receipt row that is lost or rewritten, and a gate command that is indented or starts with a home path, still get a read. Searched on origin/main: no model review, light lane, form, _approval, _read_pr_verdict, import-review, KIPI_REVIEW_LIGHT, own.get light; found: _approval in issue_runner.py refuses every light approval, close_order in prd_road.py then names a full read, pr-owner.py buys it, road-repair.py accepts the words. Missing: a close that asks the kind. Part 3 is the ticket that asks for no test.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A change of page look, content, data or notes closes its order without a model read. Today the light lane approves such a change, and then the close refuses that approval and asks for one full read. 1. issue_runner.py import-review takes the light approval when the files of the change are of a kind with 0 reads; for every other kind it refuses as before. The kind comes from the files, never from the words of the status. The receipt says that no model read it. 2. prd_road.py names the light review for such a change. 3. check_budget.py asks change-size.py for the kind. 4. The two findings of PR 1951: a receipt row that is lost or rewritten, and a gate command that is indented or starts with a home path, still get a read. Searched on origin/main: no model review, light lane, form, _approval, _read_pr_verdict, import-review, KIPI_REVIEW_LIGHT, own.get light; found: _approval in issue_runner.py refuses every light approval, close_order in prd_road.py then names a full read, pr-owner.py buys it, road-repair.py accepts the words. Missing: a close that asks the kind. Part 3 is the ticket that asks for no test.
Readers: issue_runner.py close reads the reviewed receipt, spec-merge-gate.py reads the close receipt
Writers: issue_runner.py import-review writes the receipt, as for every review
Callers: prd_road.py close_order and tiny, linear-worker.sh and pr-owner.py through prd_road.py seal
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: The import takes every light approval, whatever the files are; the case with a script beside the page has to go red.
Live check: two real page changes of the consulting site go from order to closed order on a copy, with no model read

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
