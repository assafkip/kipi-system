---
id: ASK-8083-guard
title: A cloud session has the deletion guard on, and its commit check judges only what a change adds
status: in-progress
priority: p1
parent_prd: linear:ASK-8083
allowed_files:
  - .claude/settings.json
  - settings-template.json
  - docs/SECURITY.md
  - q-system/.q-system/proposals/cloud-deletion-guard.json
  - q-system/.q-system/tests/test_cloud_deletion_guard_wired.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cloud_deletion_guard_wired.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_cloud_deletion_guard_wired.py
required_reviews: []
work_order: stated
run_step: "in a cloud session of kipi-system started from main, a made-up deletion command is refused by the guard"
serves: "One kipi-system change went from start to merged in a cloud session, with the deletion guard on and the commit check working there."
---
<!-- generated-by: prd_split.py prd=linear:ASK-8083 finding=linear-dor at=2027-01-01T00:10:52Z -->

# A cloud session has the deletion guard on, and its commit check judges only what a change adds

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8083`

## Acceptance

A Claude Code cloud session on this repo starts the deletion guard from the repo's own settings, and refuses the call when the guard cannot run. On the Mac nothing changes. Part 1 of ASK-8083; code reused from PR 1747.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A Claude Code cloud session on this repo starts the deletion guard from the repo's own settings, and refuses the call when the guard cannot run. On the Mac nothing changes. Part 1 of ASK-8083; code reused from PR 1747.
Readers: searched destructive-op-deny, CLAUDE_CODE_REMOTE and deletion guard on origin/main; found q-system/.q-system/hooks/destructive-op-deny.sh (the guard itself, started only by the user settings on the Mac) and PR 1747 (this code, in one change that was too large); missing: neither settings file of the repo starts the guard, so a cloud session ran without it
Writers: apply-claude-changes.sh writes both settings files from the proposal
Callers: Claude Code runs the first PreToolUse group before every tool call; outside a cloud session the command exits at once
Copies: settings-template.json carries the same group, and the nightly sync merges it into the 13 projects
Deliberate break: remove the group from .claude/settings.json: every test of that file has to go red
Live check: in a cloud session of kipi-system started from main, a made-up deletion command is refused by the guard

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A cloud session has the deletion guard on, and its commit check judges only what a change adds
