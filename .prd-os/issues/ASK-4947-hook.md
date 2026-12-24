---
id: ASK-4947-hook
title: The merge hook asks the work-order gate
status: in-progress
priority: p1
parent_prd: linear:ASK-4947
allowed_files:
  - q-system/.q-system/scripts/merge-bypass-gate.py
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/spec-merge-gate.py
  - q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
  - q-system/.q-system/tests/test_order_close_delta.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - python3 -m pytest -q -n 8 q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - python3 -m pytest -q -n 4 q-system/.q-system/tests/test_order_close_delta.py
required_reviews: []
work_order: stated
new_files: []
run_step: "printf '{\"tool_name\":\"Bash\",\"cwd\":\".\",\"tool_input\":{\"command\":\"gh pr merge --auto --squash 1553\"}}' | python3 q-system/.q-system/scripts/merge-bypass-gate.py | grep 'ASK-7470.md reads status: in-progress'"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4947 finding=linear-dor at=2026-12-24T05:01:37Z -->

# The merge hook asks the work-order gate

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4947`

## Acceptance

A merge typed in a session asks spec-merge-gate.py, and a merge whose work order is still open is refused with the gate's reason.

1. The refusal comes inside the hook's five seconds, because the gate asks GitHub side by side and no call twice.
2. A gate that is missing, crashes or cannot reach GitHub lets the merge through with one line and gives no permission decision. When the time is up the hook refuses and says to wait and send the command again, because a hook that the runner ends says nothing and the merge goes on unasked.
3. A PR of a Linear ticket brings its own order: the ticket's file closed in this PR, or a second file such as ASK-7444-janitor.md. An order that another PR closed does not count. Only the hook asks this, because an unattended build writes no order and nobody would answer for it.

## Work order

Outcome: A merge typed in a session asks spec-merge-gate.py, and a merge whose work order is still open is refused with the gate's reason. 1. The refusal comes inside the hook's five seconds, because the gate asks GitHub side by side and no call twice. 2. A gate that is missing, crashes or cannot reach GitHub lets the merge through with one line and gives no permission decision. When the time is up the hook refuses and says to wait and send the command again, because a hook that the runner ends says nothing and the merge goes on unasked. 3. A PR of a Linear ticket brings its own order: the ticket's file closed in this PR, or a second file such as ASK-7444-janitor.md. An order that another PR closed does not count. Only the hook asks this, because an unattended build writes no order and nobody would answer for it.
Readers: Claude Code reads the hook's permission decision before it runs a merge command, spec-merge-gate.py reads the order and its receipt at the PR head
Writers: none, the hook and the gate only read
Callers: the PreToolUse hook on every merge command in a session, pr-owner.py, automerge_arm in pr-verdict-lib.sh, lessons-daily.sh and the verify job
Copies: none
Deliberate break: Each of these must turn a required check red: the calls to GitHub go back in a row; a call is asked twice; the hook does not ask the gate; a gate that cannot answer refuses the merge; an order closed by another PR counts; a second order of the ticket does not count as this PR's own; an unattended road is held by that rule; a merge that names no PR is not asked; pr-owner.py hears a word about an order from the hook; the time is up and the hook lets the merge go on; a decision that hangs has no end; the hook's own limit does not fit in the runner's; a refusal names the refused command as the next step.
Live check: hand the installed merge-bypass-gate.py the merge of PR 1553, which merged with an open order, and read the refusal that names ASK-7470.md (the run_step above)

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The merge hook asks the work-order gate
