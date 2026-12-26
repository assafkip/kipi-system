---
id: ASK-4617-ledger-default
title: The findings ledger and the runner use the same default folder
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/scripts/issue_findings.py
  - plugins/kipi-dsse/scripts/test_issue_dir_default.py
  - plugins/kipi-dsse/scripts/test_same_fault.py
  - plugins/kipi-dsse/tests/test_defer_fix_now.py
  - plugins/kipi-dsse/tests/test_deferred_spillover_dsse.py
  - plugins/kipi-dsse/tests/test_deferred_spillover_files_linear.py
  - plugins/kipi-dsse/tests/test_deferred_spillover_shared_ledger.py
  - q-system/.q-system/scripts/test/test-review-delta-round.sh
  - q-system/.q-system/scripts/test_author_places.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_issue_dir_default.py plugins/kipi-dsse/scripts/test_same_fault.py plugins/kipi-dsse/tests/test_defer_fix_now.py plugins/kipi-dsse/tests/test_deferred_spillover_dsse.py plugins/kipi-dsse/tests/test_deferred_spillover_files_linear.py plugins/kipi-dsse/tests/test_deferred_spillover_shared_ledger.py q-system/.q-system/scripts/test_author_places.py
  - bash q-system/.q-system/scripts/test/test-review-delta-round.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_issue_dir_default.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T16:00:50Z -->

# The findings ledger and the runner use the same default folder

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

In a repo without .prd-os/config.json, a finding written by issue_findings.py is seen by issue_runner.py, so an order cannot close over it.
1. Both use .prd-os/issues/findings by default. The runner's default was corrected in June, the ledger's was forgotten.
2. With no config, a finding added through issue_findings.py makes `issue_runner.py triage` refuse while it is pending.
3. A repo with a config is not changed.

## Work order

Outcome: In a repo without .prd-os/config.json, a finding written by issue_findings.py is seen by issue_runner.py, so an order cannot close over it. 1. Both use .prd-os/issues/findings by default. The runner's default was corrected in June, the ledger's was forgotten. 2. With no config, a finding added through issue_findings.py makes `issue_runner.py triage` refuse while it is pending. 3. A repo with a config is not changed.
Readers: issue_runner.py triage and close count pending rows in this folder, author-places.py asks issue_findings.py for the folder and follows by itself
Writers: issue_findings.py add and set-disposition
Callers: issue_runner.py import-review and the agent call issue_findings.py
Copies: DEFAULT_ISSUES_DIR stands in issue_findings.py and issue_runner.py; the new test holds them together
Deliberate break: The ledger's default goes back to issues; test_the_ledger_and_the_runner_share_the_default_folder has to go red.
Live check: python3 -m pytest -q plugins/kipi-dsse/scripts/test_issue_dir_default.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The findings ledger and the runner use the same default folder
