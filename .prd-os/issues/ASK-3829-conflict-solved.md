---
id: ASK-3829-conflict-solved
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/tests/test_worker_conflict_round.py
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
  - q-system/.q-system/scripts/test/test-severity-floor.sh
  - q-system/.q-system/scripts/test/test-worker-codex-commit-timeout.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_conflict_round.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_conflict_round.py
  - bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
required_reviews: []
work_order: stated
run_step: "the cases closed_then_clash and moved_clash, every unsolved end in one kept tree, main moving again and proof.sh rerun on main"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T23:52:39Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An approved change that conflicts with main is repaired by the worker and merges. In a conflict round linear-worker.sh takes main in and leaves the conflict in the files; every builder only edits, or commits by itself. The question 'is it solved' is asked once in one function, settle_conflict, after the last builder (a second runner included) and before the push. Solved means: the last builder exited 0, was not cut by the clock and did not refuse, no conflict mark is left, no line of .sana-conflict-open is left, and the head holds both main and the PR's old head. Not solved: the edits are kept on a ref, the branch goes back to the PR's head, the merge is closed, nothing is pushed or read again, and the next round starts fresh, also after a killed worker. A round is counted with its ended run, so cap-ladder.py and the worker cannot wait for each other. Builds that are not a conflict round stay as they are. No rebase and no forced push.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An approved change that conflicts with main is repaired by the worker and merges. In a conflict round linear-worker.sh takes main in and leaves the conflict in the files; every builder only edits, or commits by itself. The question 'is it solved' is asked once in one function, settle_conflict, after the last builder (a second runner included) and before the push. Solved means: the last builder exited 0, was not cut by the clock and did not refuse, no conflict mark is left, no line of .sana-conflict-open is left, and the head holds both main and the PR's old head. Not solved: the edits are kept on a ref, the branch goes back to the PR's head, the merge is closed, nothing is pushed or read again, and the next round starts fresh, also after a killed worker. A round is counted with its ended run, so cap-ladder.py and the worker cannot wait for each other. Builds that are not a conflict round stay as they are. No rebase and no forced push.
Readers: searched MAX_CONFLICT_ROUNDS, lean-tree.sh, MERGE_HEAD, rebase round, force-with-lease, conflict_rounds, run_ended; found linear-worker.sh (starts and counts the round), cap-ladder.py and cap_states.py (take the cap after a run that ended), pr-owner.py (reads the count), attempts-ledger.py (writes it), converge.sh (reads flags and the PR), lean-tree.sh (takes main in before a build and undoes a conflict); missing: a round for a builder without git, and the question before the push. Smaller way looked at: one runner that may do git (the Claude seat) with the same question. It saves about 12 lines (the merge and the list of files without marks), but it spends the plan on every conflict, stands still under a usage pause, and leaves ladder rung 2 and the second runner without a way to solve, because Codex cannot write .git. So the worker takes main in
Writers: linear-worker.sh settle_conflict is the one place that ends a conflict round; commit_runner_edits makes no commit while the round is open
Callers: linear-worker.sh, started by kipi-dispatch.sh and converge.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: settle_conflict without the question about the last builder's exit: a half file without marks reaches the PR
Live check: the cases closed_then_clash and moved_clash, every unsolved end in one kept tree, main moving again and proof.sh rerun on main

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T03:21:22Z
Reason: CI named two neighbours: a suite that cuts second_seat_run out of the worker by name, and the time limit row of the new test file

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_worker_conflict_round.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/scripts/test/test-worker-rework-prompt.sh', 'q-system/.q-system/scripts/test/test-severity-floor.sh']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_conflict_round.py', 'bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh']
- disallowed_files: []
- run_step: the cases closed_then_clash and moved_clash, every unsolved end in one kept tree, main moving again and proof.sh rerun on main

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_worker_conflict_round.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/scripts/test/test-worker-rework-prompt.sh', 'q-system/.q-system/scripts/test/test-severity-floor.sh', 'q-system/.q-system/scripts/test/test-worker-codex-commit-timeout.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_conflict_round.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_conflict_round.py', 'bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh']
- disallowed_files: []
- run_step: the cases closed_then_clash and moved_clash, every unsolved end in one kept tree, main moving again and proof.sh rerun on main
