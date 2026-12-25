---
id: ASK-7973-several-prs
title: The PR that can be read now is not hidden behind another PR of its ticket
status: in-progress
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/test/test_cap_ladder_reads_at_once.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_reads_at_once.py
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_unread_read.py
required_reviews: []
work_order: stated
run_step: "python3 q-system/.q-system/scripts/cap-ladder.py --issue ASK-6173 | grep -c 'further capped PRs wait for their turn'"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-25T03:03:46Z -->

# The PR that can be read now is not hidden behind another PR of its ticket

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

When one ticket has several capped PRs, the ladder first takes the one it can read now (green, unread, no draft), otherwise the order stays as it was, and one log line names the PRs that wait.

## Work order

Outcome: When one ticket has several capped PRs, the ladder first takes the one it can read now (green, unread, no draft), otherwise the order stays as it was, and one log line names the PRs that wait.
Readers: cap-ladder.py main(): prs_by_issue and slug_by_pr, read once per run
Writers: none found
Callers: launchd job com.kipi.cap-ladder
Copies: none found
Deliberate break: read_first() answers False: PR 22 is not taken first and case f goes red
Live check: python3 q-system/.q-system/scripts/cap-ladder.py --issue ASK-6173 | grep -c 'further capped PRs wait for their turn'

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The PR that can be read now is not hidden behind another PR of its ticket
