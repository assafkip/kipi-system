---
id: ASK-4617-findings-first
title: Findings of a refused review are answered before the repair is pushed
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - lefthook.yml
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/commands/issue-closeout.md
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/test_import_review.py
  - q-system/.q-system/scripts/prepush-approved-head.py
  - q-system/.q-system/tests/test_prepush_approved_head.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py
  - python3 -m pytest -q q-system/.q-system/tests/test_prepush_approved_head.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py q-system/.q-system/tests/test_prepush_approved_head.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T14:04:26Z -->

# Findings of a refused review are answered before the repair is pushed

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

The findings of a refused review are taken in and answered before the repair is pushed, not only at the close.
1. `import-review` on a refused head writes the review's findings into the order's ledger as pending. It still exits 2, claims no review slot and writes no receipt. It also works with the repair already committed on top.
2. A push of a repair onto a refused head is refused while the refusal was not taken in, or while a finding in scope has no answer. The message names the command.
3. The push goes through when it cannot be judged or need not wait: no work order in the tree (fleet worker, restack), only records or main taken in, GitHub silent or not showing a refusal with a comment. What it could not judge is said.

## Work order

Outcome: The findings of a refused review are taken in and answered before the repair is pushed, not only at the close. 1. `import-review` on a refused head writes the review's findings into the order's ledger as pending. It still exits 2, claims no review slot and writes no receipt. It also works with the repair already committed on top. 2. A push of a repair onto a refused head is refused while the refusal was not taken in, or while a finding in scope has no answer. The message names the command. 3. The push goes through when it cannot be judged or need not wait: no work order in the tree (fleet worker, restack), only records or main taken in, GitHub silent or not showing a refusal with a comment. What it could not judge is said.
Readers: prepush-approved-head.py reads refused_head from the order's state and asks issue_findings.py list for open findings, issue_runner.py triage reads the pending rows
Writers: issue_runner.py import-review writes refused_head into the order's state and the rows through issue_findings.py add
Callers: lefthook.yml pre-push, step approved-head, runs prepush-approved-head.py on every push, the agent runs import-review after a refused review (commands/issue-closeout.md)
Copies: none found
Deliberate break: The push check lets a finding with no answer through; the refusal tests in both files have to go red.
Live check: python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py q-system/.q-system/tests/test_prepush_approved_head.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Findings of a refused review are answered before the repair is pushed
