---
id: ASK-3829-dead-second-reader
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_same_head_carry.py
required_reviews: []
work_order: stated
run_step: "python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T18:53:05Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A change whose second reader died twice without a verdict gets one more second read by a model that is not the first reader's, once per PR, instead of standing still for good. An answer stands, a refusal too. When that read dies as well, the record counts as a review cap, so climb() in the same script takes it as rung 1 at the next run. A reader that could not run (exit 9, a condition of the machine) is no death: the read is handed back, up to 12 ladder runs. Built-check: searched 'SEAT_MAX_STARTS', '_second_seat_once', 'died twice', 'no verdict' on origin/main; found cap-ladder.py (risk_sweep skips the state, _second_seat_once has the one extra run for carried approvals only), review-risk-lib.sh (counts two starts and names cap-ladder.py), linear-worker.sh (restarts a dead reader inside its own run); missing: the call for a reader that died twice, and a cap signature for the end.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A change whose second reader died twice without a verdict gets one more second read by a model that is not the first reader's, once per PR, instead of standing still for good. An answer stands, a refusal too. When that read dies as well, the record counts as a review cap, so climb() in the same script takes it as rung 1 at the next run. A reader that could not run (exit 9, a condition of the machine) is no death: the read is handed back, up to 12 ladder runs. Built-check: searched 'SEAT_MAX_STARTS', '_second_seat_once', 'died twice', 'no verdict' on origin/main; found cap-ladder.py (risk_sweep skips the state, _second_seat_once has the one extra run for carried approvals only), review-risk-lib.sh (counts two starts and names cap-ladder.py), linear-worker.sh (restarts a dead reader inside its own run); missing: the call for a reader that died twice, and a cap signature for the end.
Readers: review_sigs answers cap_sigs, read by main() and ladder_owns (pr-owner.py, stall-sweep.py, linear-worker.sh)
Writers: risk_sweep and _second_seat_once in cap-ladder.py write the verdict record, under the ladder's lock
Callers: cap-ladder.py main(), the two-hourly launchd job
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the skip for two dead starts comes back; the cases of a reader that died twice have to go red.
Live check: python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T19:44:07Z
Reason: review round 1: exit 9 is handed back; the empty-stamp line was wrong and is out

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_same_head_carry.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_same_head_carry.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py
