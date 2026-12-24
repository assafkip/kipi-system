---
id: ASK-7973-breaks-in-a-copy
title: A deliberate break never sits in a tree somebody commits
status: in-progress
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - plugins/prd-os/scripts/mutate.py
  - plugins/kipi-dsse/scripts/issue_runner.py
  - lefthook.yml
  - plugins/kipi-dsse/commands/issue-verify.md
  - plugins/kipi-dsse/scripts/test_worker_ticket_road.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/prd-os/.claude-plugin/plugin.json
  - plugins/prd-os/scripts/tree_copy.py
  - plugins/kipi-dsse/scripts/tree_copy.py
  - plugins/prd-os/tests/test_tree_copy.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/prd-os/tests/test_tree_copy.py
required_reviews: []
work_order: stated
new_files:
  - plugins/prd-os/scripts/tree_copy.py
  - plugins/kipi-dsse/scripts/tree_copy.py
  - plugins/prd-os/tests/test_tree_copy.py
run_step: "python3 plugins/kipi-dsse/scripts/tree_copy.py && grep -A4 '^    break-in-tree:' lefthook.yml | grep -q tree_copy.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-24T14:54:19Z -->

# A deliberate break never sits in a tree somebody commits

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

A deliberate break never sits in a tree that somebody commits or reads from.

1. mutate.py and `issue_runner.py mutant --revert-change` break a copy of the git tree and run the check there. The tree itself keeps its bytes the whole time.
2. The copy holds uncommitted, untracked and ignored files and has an index of its own. It is removed at the end, also when the run is stopped.
3. A break typed by hand for `issue_runner.py mutant <name>` stays in the tree by nature. A commit is refused until it is put back.

## Work order

Outcome: A deliberate break never sits in a tree that somebody commits or reads from. 1. mutate.py and `issue_runner.py mutant --revert-change` break a copy of the git tree and run the check there. The tree itself keeps its bytes the whole time. 2. The copy holds uncommitted, untracked and ignored files and has an index of its own. It is removed at the end, also when the run is stopped. 3. A break typed by hand for `issue_runner.py mutant <name>` stays in the tree by nature. A commit is refused until it is put back.
Readers: lefthook pre-commit reads the mark of a typed break, issue_runner.py verify reads the record of a break run, which now holds the tree's own paths again
Writers: issue_runner.py mutant writes the mark; verify removes it after a green run
Callers: every agent and worker that runs mutate.py or issue_runner.py mutant
Copies: plugins/kipi-dsse/scripts/tree_copy.py is byte-identical to plugins/prd-os/scripts/tree_copy.py, held by test_tree_copy.py
Deliberate break: Each of these must turn test_tree_copy.py red: the experiment runs in the real tree; the index is not copied; a stopped run leaves its copy behind; a run from outside the tree is accepted; the commit step ignores the mark.
Live check: python3 plugins/kipi-dsse/scripts/tree_copy.py && grep -A4 '^ break-in-tree:' lefthook.yml | grep -q tree_copy.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A deliberate break never sits in a tree somebody commits
