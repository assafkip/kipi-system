---
id: ASK-4617-next-part
title: The worker starts the next part of a ticket from main
status: closed
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/tests/test_ticket_parts.py
  - q-system/.q-system/scripts/test/test-linear-worker-already-done.sh
  - q-system/.q-system/terminal-states.json
  - q-system/.q-system/scripts/converge.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py
  - bash q-system/.q-system/scripts/test/test-linear-worker-already-done.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T20:36:11Z -->

# The worker starts the next part of a ticket from main

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

When a part of a ticket has merged, the fleet worker starts the next part from main without a person. 1. linear-worker.sh asks gh for the newest merged PR of the ticket's branch; when the kept tree does not hold that merge commit, the tree is cut again from main. 2. An old branch that is still on the remote, as in a repo that keeps merged branches, is joined with -s ours, so the push needs no force. 3. That join is not counted as work: no empty PR is opened. 4. The tree is read first on every path: uncommitted work is kept on a ref and the start goes on. An answer of gh or git that cannot be read stops the start: the claim is released, no attempt is charged, converge.sh names the reason, and the ticket goes back. Not in this change: the drafter's part lines on a redraft, the merged PR with only plan files, and the cut of a change that is already built too big.

## Work order

Outcome: When a part of a ticket has merged, the fleet worker starts the next part from main without a person. 1. linear-worker.sh asks gh for the newest merged PR of the ticket's branch; when the kept tree does not hold that merge commit, the tree is cut again from main. 2. An old branch that is still on the remote, as in a repo that keeps merged branches, is joined with -s ours, so the push needs no force. 3. That join is not counted as work: no empty PR is opened. 4. The tree is read first on every path: uncommitted work is kept on a ref and the start goes on. An answer of gh or git that cannot be read stops the start: the claim is released, no attempt is charged, converge.sh names the reason, and the ticket goes back. Not in this change: the drafter's part lines on a redraft, the merged PR with only plan files, and the cut of a change that is already built too big.
Readers: the claimed run of linear-worker.sh builds on the tree that start_next_part leaves, exec_ticket_gate.part_note says if the ticket has parts
Writers: linear-worker.sh is the one writer of the ticket's worktree while it holds the claim, worktree-reaper.py --salvage-only saves the old commits first
Callers: kipi-dispatch.sh and converge.sh run the worker
Copies: none found
Deliberate break: The worker no longer calls start_next_part; the worker suite has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The worker starts the next part of a ticket from main

## Amendments

### 2026-12-26T21:02:08Z
Reason: GitHub went red on test-terminal-states.sh: the worker's new stop had no row in terminal-states.json. The test itself cannot be a check of this order on this Mac, because com.kipi.cap-ladder is disabled there on purpose.

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_ticket_parts.py', 'q-system/.q-system/scripts/test/test-linear-worker-already-done.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py', 'bash q-system/.q-system/scripts/test/test-linear-worker-already-done.sh']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_ticket_parts.py', 'q-system/.q-system/scripts/test/test-linear-worker-already-done.sh', 'q-system/.q-system/terminal-states.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py', 'bash q-system/.q-system/scripts/test/test-linear-worker-already-done.sh']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py

### 2026-12-26T22:43:14Z
Reason: Review round 2 of PR 1773: the tree is read first on every path, leftovers are kept on a ref, and converge.sh names the reason of a failed start without a charge

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_ticket_parts.py', 'q-system/.q-system/scripts/test/test-linear-worker-already-done.sh', 'q-system/.q-system/terminal-states.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py', 'bash q-system/.q-system/scripts/test/test-linear-worker-already-done.sh']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_ticket_parts.py', 'q-system/.q-system/scripts/test/test-linear-worker-already-done.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/scripts/converge.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py', 'bash q-system/.q-system/scripts/test/test-linear-worker-already-done.sh']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py
