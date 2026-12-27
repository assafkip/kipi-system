---
id: ASK-4617-repost-link
title: A repeated approval keeps its link
status: closed
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh
  - plugins/kipi-dsse/scripts/test_import_review.py
  - q-system/.q-system/scripts/test/test-review-delta-round.sh
  - q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py
  - bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-27T02:23:27Z -->

# A repeated approval keeps its link

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A recorded approval that is posted again keeps its link, so import-review can read it. 1. post_reviewer_status in pr-review-agent.sh posts nothing over kipi/reviewer-approved=success that already stands on the head. 2. Any other repost of a recorded verdict takes over the link of the newest linked status of its own context on that head. 3. The link of a refusal is never put under an approval, and a repost with no approval behind it stays refused by import-review. Item 8 of the follow-up order of 2026-12-26. Measured: 2 of 24 approved heads were refused, PR 1702 and PR 1781.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A recorded approval that is posted again keeps its link, so import-review can read it. 1. post_reviewer_status in pr-review-agent.sh posts nothing over kipi/reviewer-approved=success that already stands on the head. 2. Any other repost of a recorded verdict takes over the link of the newest linked status of its own context on that head. 3. The link of a refusal is never put under an approval, and a repost with no approval behind it stays refused by import-review. Item 8 of the follow-up order of 2026-12-26. Measured: 2 of 24 approved heads were refused, PR 1702 and PR 1781.
Readers: issue_runner.py _approval reads the newest kipi/reviewer-approved status and its link; the merge gate reads its state
Writers: post_reviewer_status in pr-review-agent.sh; risk_promote and risk_demote in review-risk-lib.sh and receipt-carry-approval.sh write their own forms, which _approval knows
Callers: pr-review-agent.sh gate-only, same head, cap, carry, light lane and the normal end of a review
Copies: none found
Deliberate break: The refusal check on the link is taken out, so a refusal's link lands under an approval; case b of the suite has to go red.
Live check: bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A repeated approval keeps its link

## Amendments

### 2026-12-27T03:25:03Z
Reason: The stand-in of test-review-delta-round.sh answers an empty history the way gh does

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh', 'plugins/kipi-dsse/scripts/test_import_review.py']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh

After:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh', 'plugins/kipi-dsse/scripts/test_import_review.py', 'q-system/.q-system/scripts/test/test-review-delta-round.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh

### 2026-12-27T04:30:40Z
Reason: CI of 2fe47df3: a hold was not posted on an unread history, and the light-lane stand-in did not answer the history question

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh', 'plugins/kipi-dsse/scripts/test_import_review.py', 'q-system/.q-system/scripts/test/test-review-delta-round.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh

After:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh', 'plugins/kipi-dsse/scripts/test_import_review.py', 'q-system/.q-system/scripts/test/test-review-delta-round.sh', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-review-cap-posts-recorded-verdict.sh
