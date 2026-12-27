---
id: ASK-4617-carry-seats
title: Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/review-tier.py
  - q-system/.q-system/tests/test_order_close_delta.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py -k \"second or both_readers or one_answer\""
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-27T01:24:37Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

When a HIGH-risk PR's order is closed or main is merged in, the approvals of both readers move to the new head without a new read, whichever two models gave them. 1. review-tier.py carried_signal asks the same question as the read head was asked (second_signal: another model, a usable approval, on the seat's own head) and no longer a stricter one (another maker). claude-opus-5 and claude-opus-5-5, the pair of RULE-2026-12-23-TOOLSFORK, carry. 2. A head that was not approved is never carried: a refusal, a missing answer, a dead seat, the same model twice, a Claude name without a version and a push with one unread line stay held. 3. No record is rewritten by a carry.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: When a HIGH-risk PR's order is closed or main is merged in, the approvals of both readers move to the new head without a new read, whichever two models gave them. 1. review-tier.py carried_signal asks the same question as the read head was asked (second_signal: another model, a usable approval, on the seat's own head) and no longer a stricter one (another maker). claude-opus-5 and claude-opus-5-5, the pair of RULE-2026-12-23-TOOLSFORK, carry. 2. A head that was not approved is never carried: a refusal, a missing answer, a dead seat, the same model twice, a Claude name without a version and a push with one unread line stay held. 3. No record is rewritten by a carry.
Readers: risk_verdict in review-tier.py, called by risk_hold in review-risk-lib.sh, which post_reviewer_status, risk_carry_ok and risk_promote ask, risk_seat_carried_from in review-risk-lib.sh reads the seat's record and gives its head only when approval_carry_paths says carry
Writers: pr-review-agent.sh writes a seat's record after a real read; cap-ladder.py _carry_record copies it to a successor PR at the same head; risk_demote rewrites the first seat's record at the same head
Callers: review-risk-lib.sh risk_hold is the one caller with --carried-from
Copies: none found
Deliberate break: carried_signal looks for another maker again: the claude-opus-5-5 case has to go red. carried_signal says yes without asking second_signal: the refusal case has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py -k "second or both_readers or one_answer"

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
