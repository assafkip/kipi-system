---
id: ASK-3829-too-big-lane
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap_states.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
  - q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh
  - bash q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh
required_reviews: []
work_order: stated
run_step: "after the merge, next_actor of the live copy, read only, answers for Chief PR 1054 (ASK-7259) and consulting PR 1215 (ASK-1414) that this run cuts the ticket"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "On main at 4d672e169 next_actor answers 'no open PR on sana/ask-7259: a build' while PR 1054 is open and refused as too big, and the two new cases of test-linear-worker-refusal-cut.sh fail."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T02:57:21Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An open PR that was refused as too big is cut by the worker, also when its branch is sana/<id>-<suffix>. cap_states.py finish-branch, which the worker, converge.sh and the dispatcher ask already, names that branch too; the worker offers such a PR although it is a lane branch and although it is at the review cap. Proven by the tests test-linear-worker-refusal-cut.sh and test-worker-wip-ceiling.sh. Structure step 1. Builder: Sana by hand, 40 lines in three existing functions.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An open PR that was refused as too big is cut by the worker, also when its branch is sana/<id>-<suffix>. cap_states.py finish-branch, which the worker, converge.sh and the dispatcher ask already, names that branch too; the worker offers such a PR although it is a lane branch and although it is at the review cap. Proven by the tests test-linear-worker-refusal-cut.sh and test-worker-wip-ceiling.sh. Structure step 1. Builder: Sana by hand, 40 lines in three existing functions.
Readers: searched too big, refused.json, agent sana, lane branch, finish-branch, then code_ask.py by what it does; found next_actor and cut_refused_pr (know the cut, look at one branch name), cap_states.py finish-branch (the one reader of a branch that is not sana/<id>, asked by linear-worker.sh twice, converge.sh and kipi-dispatch.sh), review-redrive.py (finds suffix branches, names no next step), is_lane_branch in cap-ladder.py (tests one name, lists nothing); missing: the way from a ticket to its too big PR on another branch
Writers: pr-review-agent.sh size_door through review-rounds.py refuse stays the one writer of the refusal record; this order only reads it
Callers: linear-worker.sh next_actor and its issue loop, converge.sh, kipi-dispatch.sh branch guard; cap-ladder.py reads the actor of the refusal and waits for it
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; the synced copy of each project, moved by kipi-update.sh
Deliberate break: the call of too_big_branch, a branch of cap_states.py finish_branch proven by the script test-linear-worker-refusal-cut.sh, is taken out: the worker builds beside the open PR
Live check: after the merge, next_actor of the live copy, read only, answers for Chief PR 1054 (ASK-7259) and consulting PR 1215 (ASK-1414) that this run cuts the ticket

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
