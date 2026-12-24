---
id: ASK-4947-carry
title: An approval stays over a merge of main and the close, in any order
status: in-progress
priority: p1
parent_prd: linear:ASK-4947
allowed_files:
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/scripts/order-close-delta.py
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/review-tier.py
  - q-system/.q-system/tests/test_order_close_delta.py
  - q-system/.q-system/scripts/test/test-review-approval-carry.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q -n 8 q-system/.q-system/tests/test_order_close_delta.py
  - bash q-system/.q-system/scripts/test/test-review-approval-carry.sh
required_reviews: []
work_order: stated
run_step: "git fetch -q origin refs/pull/1667/head && bash -c '. q-system/.q-system/scripts/pr-verdict-lib.sh; approval_carry_paths . origin/main 813c1aea2a1dec4d9ff2f0bce25dbf8c9beae1ee f2c54e4aa' | grep -x carry"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4947 finding=linear-dor at=2026-12-24T16:03:58Z -->

# An approval stays over a merge of main and the close, in any order

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4947`

## Acceptance

An approval stays when the push after it holds only merges of main and the close of the work order, in any order. A conflict resolved by hand, one more line in a merge commit, a merge of anything that is not main, and a change by main to a file the PR changes too are still read. The second reader's approval of a high-risk PR carries by the same rules, under its own name, and only when the first reader was another maker's model. The runtime receipt of a close comes along when the close row names that file and its sha256. A push of the receipt alone, made while the first approval still waits for the second reader, keeps that approval, and a second answer that comes late still opens the gate.

## Work order

Outcome: An approval stays when the push after it holds only merges of main and the close of the work order, in any order. A conflict resolved by hand, one more line in a merge commit, a merge of anything that is not main, and a change by main to a file the PR changes too are still read. The second reader's approval of a high-risk PR carries by the same rules, under its own name, and only when the first reader was another maker's model. The runtime receipt of a close comes along when the close row names that file and its sha256. A push of the receipt alone, made while the first approval still waits for the second reader, keeps that approval, and a second answer that comes late still opens the gate.
Readers: pr-review-agent.sh reads the answer before it starts a review, and posts the approval on the new head when it says carry, risk_hold in review-risk-lib.sh asks it for the second reader's own head
Writers: post_reviewer_status in pr-review-agent.sh stays the one writer of the approval on GitHub
Callers: pr-review-agent.sh, review-risk-lib.sh
Copies: none found
Deliberate break: Each of these must turn test_order_close_delta.py red: a step that does not carry is passed over; the part between two merges is not judged; the second reader's head is not looked up; two readers of one maker count as two; a runtime receipt with other bytes comes along; a push of the receipt alone is not known; a late second answer asks for this head in the first record. And test-review-approval-carry.sh: any pending counts as an approval that waits
Live check: git fetch -q origin refs/pull/1667/head && bash -c '. q-system/.q-system/scripts/pr-verdict-lib.sh; approval_carry_paths . origin/main 813c1aea2a1dec4d9ff2f0bce25dbf8c9beae1ee f2c54e4aa' | grep -x carry

## Deliverables

<!-- Check each box when it ships. -->
- [ ] An approval stays over a merge of main and the close, in any order
