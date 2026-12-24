---
id: ASK-7444-repair-first
title: A waiting repair is asked for before a fresh ticket
status: in-progress
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - kipi-dispatch.sh
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/test-ci-redrive.sh
  - q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh
  - q-system/.q-system/scripts/test/test-dispatch-pinned.sh
  - q-system/.q-system/scripts/test/test-review-chain.sh
  - q-system/.q-system/scripts/test/test-worker-ready-json.sh
  - q-system/.q-system/tests/test_redrive_leaves_out_refused.py
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-ci-redrive.sh
  - bash q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh
  - bash q-system/.q-system/scripts/test/test-dispatch-pinned.sh
  - bash q-system/.q-system/scripts/test/test-review-chain.sh G4b
  - bash q-system/.q-system/scripts/test/test-worker-ready-json.sh
  - python3 -m pytest -q q-system/.q-system/tests/test_redrive_leaves_out_refused.py
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/linear-worker.sh --may-start"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T16:50:00Z -->

# A waiting repair is asked for before a fresh ticket

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

Measured 2026-12-24: 14.7 and 19.0 minutes from a refusal to the start of its repair, 75 to 100 seconds for each start. About 60 of those seconds read the board for a fresh ticket that was then thrown away.

## Acceptance

1. A pass asks both repair selectors first. It reads the board for a fresh ticket only when neither has a repair.
2. A repair starts only when the usage brake, the git fetch and Linear let a run start. Else no attempt is claimed.
3. A refusal that starts the dispatcher leaves a turn for its repo. The next pass takes that repo first, once, also in a tick that is already running. The urgent slot stays ahead of it.
4. A repair that the shared-files gate or its branch refuses keeps its repo in the tick. The refused branch spends that repair's attempt once.

## Work order

Outcome: A pass asks both repair selectors first and reads the board for a fresh ticket only when neither has a repair. A repair starts only when the usage brake, the git fetch and Linear let a run start. A refusal that starts the dispatcher leaves a turn for its repo, and the next pass takes that repo first, once.
Readers: kipi-dispatch.sh reads the exit code and the words of linear-worker.sh --may-start with the guards it has; repair_turn_file reads ~/.config/kipi/repair-turns
Writers: kick_dispatcher in pr-review-agent.sh is the one writer of a turn; the dispatcher removes it when it takes it
Callers: com.kipi.dispatch runs kipi-dispatch-pinned.sh every tick, which runs kipi-dispatch.sh once per pass
Copies: the pinned dispatch checkout carries all three files at one commit
Deliberate break: Each of these must turn a required check red: the fresh pick asked before the repair; the repair started without --may-start; a turn that is kept, that skips the shared-files gate, or that nothing reads.
Live check: after the merge, the time from a refusal to its repair and the seconds of one repair start in dispatch.log, against 14.7 and 19.0 minutes and 75 to 100 seconds

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A waiting repair is asked for before a fresh ticket
