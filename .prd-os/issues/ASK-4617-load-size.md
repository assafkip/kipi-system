---
id: ASK-4617-load-size
title: The load of an order says when its files are over the PR size
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/test_size_class_depth.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_size_class_depth.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_size_class_depth.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T15:57:19Z -->

# The load of an order says when its files are over the PR size

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

`issue_runner.py load` says at once when the order's own files already hold more changed lines than one PR may have.
1. The number and the limit are change-size.py's `pr_size`, counted against the repo's diff base. Only files inside the order's allowed_files count. The note names the number, the limit, the five biggest files and what to do.
2. The note is on stderr and as `size_note` in the output. The load itself goes on, exit 0.
3. An order within the limit loads without a word. When the count is not possible (no change-size.py, no diff base), the note says so and why.

## Work order

Outcome: `issue_runner.py load` says at once when the order's own files already hold more changed lines than one PR may have. 1. The number and the limit are change-size.py's `pr_size`, counted against the repo's diff base. Only files inside the order's allowed_files count. The note names the number, the limit, the five biggest files and what to do. 2. The note is on stderr and as `size_note` in the output. The load itself goes on, exit 0. 3. An order within the limit loads without a word. When the count is not possible (no change-size.py, no diff base), the note says so and why.
Readers: the agent that runs /issue-start or issue_runner.py load reads the note
Writers: none found
Callers: cmd_load in issue_runner.py calls _order_size_note once, after the state is written
Copies: none found
Deliberate break: The note counts every changed file, not only the order's own; the test with the big outside file has to go red.
Live check: python3 -m pytest -q plugins/kipi-dsse/scripts/test_size_class_depth.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The load of an order says when its files are over the PR size
