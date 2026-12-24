---
id: ASK-7405-follower
title: Every checkout reaches its main and keeps the work merged there
status: in-progress
priority: p1
parent_prd: linear:ASK-7405
allowed_files:
  - .prd-os/issues/ASK-7405-follower.md
  - q-system/.q-system/checkout-follow.json
  - q-system/.q-system/scripts/checkout-follow.py
  - q-system/.q-system/tests/test_checkout_follow_ask_7062.py
  - q-system/.q-system/tests/test_checkout_follow_merge_ask_7062.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_checkout_follow_merge_ask_7062.py
required_reviews: []
work_order: diff
new_files:
  - .prd-os/issues/ASK-7405-follower.md
---

# Every checkout reaches its main and keeps the work merged there

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7405`

## Acceptance

1. A project with no row of its own merges its upstream, so local commits of the updater no longer stop it for good.
2. In a conflict, a project's merged work wins over a synced copy, and kipi-system's version of today never loses to an older one.
3. Files an earlier merge of this script settled the wrong way come back once, as a new commit. An edited file, a file a later sync wrote and a merge a person made are left alone.
4. A checkout that cannot move names who is next. An offline laptop pages nothing.
5. No history is rewritten, nothing is pushed, and no uncommitted file changes.

## Work order

built from the diff, readers/writers/callers/copies not stated.

## Deliverables

- [ ] The rule, the default row and their tests
- [ ] The files in the one checkout that lost them are back, by the deployed job
