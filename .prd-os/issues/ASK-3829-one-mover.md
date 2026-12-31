---
id: ASK-3829-one-mover
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/cap_states.py
  - q-system/.q-system/scripts/prepush-approved-head.py
  - q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json
  - q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py
  - q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
  - q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh
  - q-system/.q-system/tests/test_worker_red_round.py
  - q-system/.q-system/tests/test_prepush_approved_head.py
  - q-system/.q-system/scripts/test/test-worker-next-actor.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-next-actor.sh
  - bash q-system/.q-system/scripts/test/test-linear-worker-refusal-cut.sh
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_red_round.py -k nobody_read
required_reviews: []
work_order: stated
run_step: "after the merge, next_actor of the live copy, read only, names worker-red for Chief PR 1202 and 1204 and cap-ladder for PR 1023, and no answer names review-redrive for a PR it does not offer"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "On main at 8292ae0bb the live worker's dry run says review-redrive for Chief PRs 1023, 1202 and 1204; review-redrive.py offers 1023 no time, refuses 1202 for its red check and has spent its one try on 1204, while cap-ladder.py waits for the worker on 1023 and 1204."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T03:55:19Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A PR nobody moved gets one next step, and the job it names takes it. The worker repairs a red head that no reviewer may read; the ladder is named when it holds the PR; a rung gives the spent drift rounds back; a too big PR is cut although three attempts are spent. The push guard says about a minor what the ledger and the close already do. Proven by the tests test-worker-next-actor.sh, test_worker_red_round.py, test_cap_ladder_no_same_head.py and test-linear-worker-refusal-cut.sh. Structure steps 7 and 8, and the three minor remarks on PR 1973. Builder: Sana by hand, a few lines in five existing functions.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A PR nobody moved gets one next step, and the job it names takes it. The worker repairs a red head that no reviewer may read; the ladder is named when it holds the PR; a rung gives the spent drift rounds back; a too big PR is cut although three attempts are spent. The push guard says about a minor what the ledger and the close already do. Proven by the tests test-worker-next-actor.sh, test_worker_red_round.py, test_cap_ladder_no_same_head.py and test-linear-worker-refusal-cut.sh. Structure steps 7 and 8, and the three minor remarks on PR 1973. Builder: Sana by hand, a few lines in five existing functions.
Readers: searched next actor, waits_for_rework, drift_rounds, gate20_review, red required check, then code_ask.py by what it does; found next_actor (one answer, named review-redrive.py after its one try), review-redrive.py (refuses a red head and makes one try), cap-ladder.py clear_caps (gives back attempts and conflict rounds) and ladder_owns, ci-redrive.py (one try, then hands over), the red round of approved PRs in linear-worker.sh; missing: the same red round for a head nobody read, and the drift rounds in the clear
Writers: attempts-ledger.py stays the one writer of the counters; cap-ladder.py asks its verb clear-drift, which linear-worker.sh asks already
Callers: linear-worker.sh issue loop and the dry run kipi-dispatch.sh reads; cap-ladder.py at each rung and at each clear it runs again; lefthook pre-push for the guard's sentence
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; the synced copy of each project, moved by kipi-update.sh
Deliberate break: the item clear-drift, a branch of cap-ladder.py clear_caps proven by the script test_cap_ladder_no_same_head.py, is taken out: the ladder hands the PR back and the worker still counts 2 of 2 drift rounds
Live check: after the merge, next_actor of the live copy, read only, names worker-red for Chief PR 1202 and 1204 and cap-ladder for PR 1023, and no answer names review-redrive for a PR it does not offer

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
