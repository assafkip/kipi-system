---
id: ASK-7973-breaks-in-a-copy
title: A deliberate break never sits in a tree somebody commits
status: closed
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - plugins/prd-os/scripts/mutate.py
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/commands/issue-verify.md
  - plugins/kipi-dsse/scripts/test_worker_ticket_road.py
  - plugins/kipi-dsse/scripts/test_issue_runner_canary.py
  - plugins/kipi-dsse/scripts/test_issue_runner_verifiable_green.py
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
run_step: "cmp plugins/prd-os/scripts/tree_copy.py plugins/kipi-dsse/scripts/tree_copy.py && python3 plugins/kipi-dsse/scripts/issue_runner.py mutant --help | grep -q -- '--anchor ANCHOR'"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-24T14:54:19Z -->

# A deliberate break never sits in a tree somebody commits

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

A deliberate break never sits in a tree that somebody commits or reads from.

1. mutate.py and `issue_runner.py mutant --revert-change` break a copy of the git tree and run the check there. The tree itself keeps its bytes the whole time.
2. The copy holds uncommitted, untracked and ignored files and has an index of its own. It is removed at the end, also when the run is stopped.
3. `issue_runner.py mutant <name>` takes the one text to replace (--file, --anchor, --replacement) and breaks the copy. A break typed into the tree by hand is not taken any more.

## Work order

Outcome: A deliberate break never sits in a tree that somebody commits or reads from. 1. mutate.py and `issue_runner.py mutant --revert-change` break a copy of the git tree and run the check there. The tree itself keeps its bytes the whole time. 2. The copy holds uncommitted, untracked and ignored files and has an index of its own. It is removed at the end, also when the run is stopped. 3. `issue_runner.py mutant <name>` takes the one text to replace (--file, --anchor, --replacement) and breaks the copy. A break typed into the tree by hand is not taken any more.
Readers: issue_runner.py verify reads the record of a break run, which now holds the tree's own paths again
Writers: issue_runner.py mutant writes the record of the run, as before
Callers: every agent and worker that runs mutate.py or issue_runner.py mutant
Copies: plugins/kipi-dsse/scripts/tree_copy.py is byte-identical to plugins/prd-os/scripts/tree_copy.py, held by test_tree_copy.py
Deliberate break: Each of these must turn test_tree_copy.py red: the experiment runs in the real tree; the index is not copied; a stopped run leaves its copy behind; a run from outside the tree is accepted. And test_worker_ticket_road.py red: the one-line break is made in the tree itself.
Live check: the two tree_copy.py are the same file, and issue_runner.py mutant --help names --anchor

## Deliverables

<!-- Check each box when it ships. -->
- [x] A deliberate break never sits in a tree somebody commits

## Amendments

### 2026-12-24T16:18:28Z
Reason: The review found that the mark of a typed break can be disarmed; the runner now makes every break itself, in the copy.

Before:
- allowed_files: ['plugins/prd-os/scripts/mutate.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'lefthook.yml', 'plugins/kipi-dsse/commands/issue-verify.md', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/prd-os/.claude-plugin/plugin.json', 'plugins/prd-os/scripts/tree_copy.py', 'plugins/kipi-dsse/scripts/tree_copy.py', 'plugins/prd-os/tests/test_tree_copy.py']
- required_checks: ['python3 -m pytest -q plugins/prd-os/tests/test_tree_copy.py']
- disallowed_files: []
- run_step: python3 plugins/kipi-dsse/scripts/tree_copy.py && grep -A4 '^    break-in-tree:' lefthook.yml | grep -q tree_copy.py

After:
- allowed_files: ['plugins/prd-os/scripts/mutate.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/commands/issue-verify.md', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'plugins/kipi-dsse/scripts/test_issue_runner_canary.py', 'plugins/kipi-dsse/scripts/test_issue_runner_verifiable_green.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/prd-os/.claude-plugin/plugin.json', 'plugins/prd-os/scripts/tree_copy.py', 'plugins/kipi-dsse/scripts/tree_copy.py', 'plugins/prd-os/tests/test_tree_copy.py']
- required_checks: ['python3 -m pytest -q plugins/prd-os/tests/test_tree_copy.py']
- disallowed_files: []
- run_step: cmp plugins/prd-os/scripts/tree_copy.py plugins/kipi-dsse/scripts/tree_copy.py && python3 plugins/kipi-dsse/scripts/issue_runner.py mutant --help | grep -q -- '--anchor ANCHOR'
