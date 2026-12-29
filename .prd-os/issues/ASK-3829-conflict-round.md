---
id: ASK-3829-conflict-round
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/tests/test_worker_closes_order.py
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
  - q-system/.q-system/scripts/test/test-severity-floor.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_closes_order.py
  - bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
required_reviews: []
work_order: stated
run_step: "the cases closed_then_clash and moved_clash, an unsolved conflict, main moving again and proof.sh rerun on main"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T20:06:19Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An approved change that conflicts with main is repaired by the worker and merges: in a conflict round linear-worker.sh takes main in itself and leaves the conflict in the files, the builder only edits files, the worker refuses to commit while a conflict mark is left, commits the merge and pushes it normally. No rebase and no forced push. A conflict the builder does not solve is never pushed: the edits are kept on a ref, the round is counted, and cap-ladder.py takes it at the cap. Builds that are not a conflict round stay as they are.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An approved change that conflicts with main is repaired by the worker and merges: in a conflict round linear-worker.sh takes main in itself and leaves the conflict in the files, the builder only edits files, the worker refuses to commit while a conflict mark is left, commits the merge and pushes it normally. No rebase and no forced push. A conflict the builder does not solve is never pushed: the edits are kept on a ref, the round is counted, and cap-ladder.py takes it at the cap. Builds that are not a conflict round stay as they are.
Readers: searched MAX_CONFLICT_ROUNDS, lean-tree.sh, MERGE_HEAD, rebase round, force-with-lease; found linear-worker.sh (counts and builds the round), pr-owner.py (counts), lean-tree.sh (takes main in before a build and undoes a conflict), verify.sh (reads MERGE_HEAD and checks only the branch's own diff); missing: a round that leaves the conflict in the files for a builder without git
Writers: linear-worker.sh commit_runner_edits is the one place that commits a builder's edits; it also concludes the merge
Callers: linear-worker.sh, started by kipi-dispatch.sh and converge.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the worker without the check for marks: an unsolved conflict is committed and pushed
Live check: the cases closed_then_clash and moved_clash, an unsolved conflict, main moving again and proof.sh rerun on main

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
