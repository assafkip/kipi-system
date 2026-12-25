---
id: ASK-7405-settings-proof
title: The proof of an exact copy covers .claude/settings.json, and an old request for changes gives way to it
status: closed
priority: p1
parent_prd: linear:ASK-7405
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/skeleton_bytes.py
  - q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
  - q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py
  - bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
required_reviews: []
work_order: stated
run_step: "python3 q-system/.q-system/scripts/skeleton_bytes.py approved"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7405 finding=linear-dor at=2026-12-24T18:56:29Z -->

# The proof of an exact copy covers .claude/settings.json, and an old request for changes gives way to it

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7405`

## Acceptance

A sync PR that holds only kipi-system's own files gets its approval from the proof in every project. 1. The updater makes .claude/settings.json anew for each project, so the proof makes that merge again from the project's own file and kipi-system's template and compares the result. 2. A settings file that differs from that merge in one value is no copy and gets the full review. 3. An old REQUEST CHANGES on a sync PR gives way to the proof, and the approval says so. 4. An open BLOCK keeps its full review.

## Work order

Outcome: A sync PR that holds only kipi-system's own files gets its approval from the proof in every project. 1. The updater makes .claude/settings.json anew for each project, so the proof makes that merge again from the project's own file and kipi-system's template and compares the result. 2. A settings file that differs from that merge in one value is no copy and gets the full review. 3. An old REQUEST CHANGES on a sync PR gives way to the proof, and the approval says so. 4. An open BLOCK keeps its full review.
Readers: pr-review-agent.sh, light_lane_why, review-risk-lib.sh, carry_lane_why and risk_hold
Writers: none, the proof only reads git
Callers: pr-owner.py, which starts the review of a sync PR, cap-ladder.py's sweep, through --gate-only
Copies: none
Deliberate break: Each of these must turn a test red: a changed JSON type passes as equal; made_again answers yes without the merge; an old REQUEST CHANGES sends an exact copy to a full review; an open BLOCK gives way to the proof.
Live check: python3 q-system/.q-system/scripts/skeleton_bytes.py approved

## Deliverables

<!-- Check each box when it ships. -->
- [x] The proof of an exact copy covers .claude/settings.json, and an old request for changes gives way to it

## Amendments

### 2026-12-24T23:55:58Z
Reason: First read: true and 1 were equal in the comparison, and the status was cut before it named the old refusal

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/skeleton_bytes.py', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/skeleton_bytes.py approved

After:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/skeleton_bytes.py', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/skeleton_bytes.py approved
