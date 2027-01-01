---
id: ASK-8317-page
title: Claude setup project: weekly cloud upkeep task on, and the setup check page on main and run on 13 projects
status: in-progress
priority: p1
parent_prd: linear:ASK-8317
allowed_files:
  - q-system/methodology/claude-code-setup-check.md
  - SETUP.md
  - q-system/.q-system/tests/test_setup_check_page.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_setup_check_page.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_setup_check_page.py
required_reviews: []
work_order: stated
run_step: "the page opens from the live copy and is run on each of the 13 projects, one result per project"
serves: "2\\. The setup check page is on main, it was run on each of the 13 projects, and the founder got one final report."
---
<!-- generated-by: prd_split.py prd=linear:ASK-8317 finding=linear-dor at=2027-01-01T00:19:13Z -->

# Claude setup project: weekly cloud upkeep task on, and the setup check page on main and run on 13 projects

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8317`

## Acceptance

The setup check page that compares a project's Claude Code setup with Boris Cherny's twelve tips is on main, linked from the setup guide, and reaches the 13 projects through the nightly sync. Part 1 of ASK-8317; the page is commit 3cc25e82e, made shorter.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The setup check page that compares a project's Claude Code setup with Boris Cherny's twelve tips is on main, linked from the setup guide, and reaches the 13 projects through the nightly sync. Part 1 of ASK-8317; the page is commit 3cc25e82e, made shorter.
Readers: searched setup check, Boris, auto mode, verify skill in docs, q-system/methodology and SETUP.md on origin/main; found docs/SECURITY.md and .claude/skills/verify/SKILL.md, which are two of the things this page checks for, and commit 3cc25e82e on branch worktree-claude-code-setup-check, which is this page and was never merged; missing: no page on main says how to check a project's setup
Writers: none; the page is read by an agent and changes nothing
Callers: a person who asks Claude to read the page, from the line in SETUP.md
Copies: q-system/methodology goes to the 13 projects through the nightly sync; SETUP.md stays here
Deliberate break: delete the page: all three tests have to go red
Live check: the page opens from the live copy and is run on each of the 13 projects, one result per project

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Claude setup project: weekly cloud upkeep task on, and the setup check page on main and run on 13 projects
