---
id: ASK-7405-setup-parts
title: A daily list of the setup parts each project lacks, and kipi new with the setup
status: in-progress
priority: p1
parent_prd: linear:ASK-7405
allowed_files:
  - kipi-new-instance.sh
  - q-system/.q-system/scripts/new-setup-check.py
  - q-system/.q-system/scripts/setup_parts.py
  - q-system/.q-system/tests/test_setup_parts_ask_7405.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_setup_parts_ask_7405.py
required_reviews: []
work_order: stated
run_step: "grep -A15 '^SETUP ' \"$HOME/.local/state/kipi/kipi-system/logs/new-setup-check.out.log\" | tail -15 | grep ."
---
<!-- generated-by: prd_split.py prd=linear:ASK-7405 finding=linear-dor at=2026-12-24T17:07:41Z -->

# A daily list of the setup parts each project lacks, and kipi new with the setup

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7405`

## Acceptance

Every registered project's missing setup parts are read each day, and a new project starts with them. 1. The daily setup check prints each project with the parts it has and lacks, and writes what puts each missing part there. 2. The list only reads: it installs nothing in a project and opens no ticket. 3. A project path that is gone or cannot be read is named and never counts as complete. 4. kipi new writes the commit check, the test list and the PRD OS config, and its first commit already runs the check. 5. setup_parts.py pr makes one draft pull request for one project from a throwaway worktree, never from the checkout.

## Work order

Outcome: Every registered project's missing setup parts are read each day, and a new project starts with them. 1. The daily setup check prints each project with the parts it has and lacks, and writes what puts each missing part there. 2. The list only reads: it installs nothing in a project and opens no ticket. 3. A project path that is gone or cannot be read is named and never counts as complete. 4. kipi new writes the commit check, the test list and the PRD OS config, and its first commit already runs the check. 5. setup_parts.py pr makes one draft pull request for one project from a throwaway worktree, never from the checkout.
Readers: com.kipi.new-setup-check, daily at 7:40, prints the list from the state file's rows
Writers: setup_parts.report is the one writer of ~/.local/state/kipi/new-setup-parts/latest.json
Callers: new-setup-check.py, kipi-new-instance.sh
Copies: none found
Deliberate break: Each of these must turn a test red: a project that cannot be read counts as complete; kipi new leaves out the commit check; the pull request's branch starts at the checkout instead of the project's own main.
Live check: grep -A15 '^SETUP ' "$HOME/.local/state/kipi/kipi-system/logs/new-setup-check.out.log" | tail -15 | grep .

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A daily list of the setup parts each project lacks, and kipi new with the setup
