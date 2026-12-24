---
id: ASK-7973-start-at-refusal
title: The second reader's refusal starts the repair at once
status: in-progress
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/test-review-chain.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-review-chain.sh G4b
required_reviews: []
work_order: stated
new_files: []
run_step: "grep -rhE --include='*.log' 'dispatcher started for the repair|no dispatcher start for PR' \"$HOME/.local/state/kipi/risk-second-seat\" | tail -3 | grep ."
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-24T13:46:25Z -->

# The second reader's refusal starts the repair at once

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

When the second reader refuses a change that the first one approved, the repair starts then, not at the dispatcher's next 15-minute tick.

1. After the refusal is on record, the reviewer starts com.kipi.dispatch once. (Corrected 2026-12-24: launchd drops a start of a running job, so a start during a round was lost; ASK-7973-start-after-run repairs it.)
2. No start for an approval, for a replay, for a PR without a ticket, or for a ticket a session's lane holds; the lane is named in the log.
3. A test never starts the live job, and a start that fails is said and leaves the PR to the next tick.

## Work order

Outcome: When the second reader refuses a change that the first one approved, the repair starts then, not at the dispatcher's next 15-minute tick. 1. After the refusal is on record, the reviewer starts com.kipi.dispatch once. (Corrected 2026-12-24: launchd drops a start of a running job, so a start during a round was lost; ASK-7973-start-after-run repairs it.) 2. No start for an approval, for a replay, for a PR without a ticket, or for a ticket a session's lane holds; the lane is named in the log. 3. A test never starts the live job, and a start that fails is said and leaves the PR to the next tick.
Readers: com.kipi.dispatch, whose tick runs review-redrive.py, which reads the refused verdict record
Writers: none new: risk_demote in review-risk-lib.sh stays the writer of the refused record
Callers: post_reviewer_status in pr-review-agent.sh, which the second reader's run ends with
Copies: kick_cap_ladder in pr-review-agent.sh starts com.kipi.cap-ladder at the round cap, and keeps doing so
Deliberate break: Each of these must turn case G4b of test-review-chain.sh red: the dispatcher is not started; it is started before the refusal is on record; it is started for a ticket a lane holds; it is started after an approval.
Live check: grep -rhE --include='*.log' 'dispatcher started for the repair|no dispatcher start for PR' "$HOME/.local/state/kipi/risk-second-seat" | tail -3 | grep .

## Deliverables

<!-- Check each box when it ships. -->
- [x] The second reader's refusal starts the repair at once
