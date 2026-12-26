---
id: ASK-7405-social-voice-settle
title: The Mac's copy of social-voice takes PR 4 by itself
status: in-progress
priority: p1
parent_prd: linear:ASK-7405
allowed_files:
  - q-system/.q-system/checkout-follow.json
  - q-system/.q-system/tests/test_checkout_follow_merge_ask_7062.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_checkout_follow_merge_ask_7062.py
required_reviews: []
work_order: stated
run_step: "git -C \"$HOME/projects/social-voice\" merge-base --is-ancestor f2d185b27 HEAD && echo settled"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7405 finding=linear-dor at=2026-12-24T20:36:55Z -->

# The Mac's copy of social-voice takes PR 4 by itself

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7405`

## Acceptance

The Mac's copy of social-voice reaches GitHub's version of 6 files with no merge by hand. 1. 24 hours after the follower first holds them on the new row, it takes GitHub's version of each. 2. The Mac's version of each one stays as a copy, and the log names it. 3. No other project's row changes.

## Work order

Outcome: The Mac's copy of social-voice reaches GitHub's version of 6 files with no merge by hand. 1. 24 hours after the follower first holds them on the new row, it takes GitHub's version of each. 2. The Mac's version of each one stays as a copy, and the log names it. 3. No other project's row changes.
Readers: checkout-follow.py, every 5 minutes, through com.kipi.checkout-follow
Writers: none, the row is edited in a pull request
Callers: checkout-follow.py, load_targets
Copies: none
Deliberate break: Take the settle setting out of the social-voice row. The new test must turn red.
Live check: git -C "$HOME/projects/social-voice" merge-base --is-ancestor f2d185b27 HEAD && echo settled

## Deliverables

<!-- Check each box when it ships. -->
- [x] The Mac's copy of social-voice takes PR 4 by itself
