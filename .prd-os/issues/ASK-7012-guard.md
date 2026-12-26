---
id: ASK-7012-guard
title: The commit guard reads escapes, stored passages and agent-file texts
status: in-progress
priority: p1
parent_prd: linear:ASK-7012
allowed_files:
  - q-system/.q-system/scripts/client-name-guard.py
  - q-system/.q-system/scripts/client-name-pretool.py
  - q-system/.q-system/scripts/test/test-client-name-guard.py
  - q-system/.q-system/scripts/test/test-client-name-pretool.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-client-name-guard.py
  - python3 q-system/.q-system/scripts/test/test-client-name-pretool.py
required_reviews: []
work_order: stated
run_step: "python3 q-system/.q-system/scripts/client-name-guard.py --scan-tracked"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7012 finding=linear-dor at=2026-12-24T20:42:17Z -->

# The commit guard reads escapes, stored passages and agent-file texts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7012`

## Acceptance

client-name-guard.py reads a string escape as its letter, refuses a passage the store lists, and refuses the text of a business agent's file. The PR-text hook refuses a stored passage too.

## Work order

Outcome: client-name-guard.py reads a string escape as its letter, refuses a passage the store lists, and refuses the text of a business agent's file. The PR-text hook refuses a stored passage too.
Readers: lefthook.yml commit-msg runs client-name-guard.py --message, client-name-pretool.py loads the guard for gh pr text, pr-review-agent.sh uses --redact, unchanged
Writers: build_passages.py in the store writes the passage list
Callers: lefthook.yml, client-name-pretool.py, pr-review-agent.sh
Copies: none found
Deliberate break: Make stored_passages return 0, _views return the text as typed, or is_agent_text return False: test-client-name-guard.py goes red each time.
Live check: python3 q-system/.q-system/scripts/client-name-guard.py --scan-tracked

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The commit guard reads escapes, stored passages and agent-file texts
