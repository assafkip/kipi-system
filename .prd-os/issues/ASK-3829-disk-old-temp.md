---
id: ASK-3829-disk-old-temp
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/disk_janitor.py
  - q-system/.q-system/tests/test_disk_janitor_session_scratch.py
  - q-system/output/rca/rca-ticket-scratch-second-temp-root-2026-12-29.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_disk_janitor_session_scratch.py
required_reviews: []
work_order: stated
run_step: "the cleaner's own --apply run removes the idle review folders of PR 977 from the system temp folder, and the log names what it saved"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T20:39:59Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The cleaner's rule systmp-ticket-scratch also takes idle folders that our own reviews, tests and simulations left in the two temp places, known by the shape of the name and always with the proof: a folder in use, one put there within a day and one with a secret file stay, and what no remote holds is saved and read back before a folder goes. It opens a folder a test left shut before it proves it, as the two scratchpad rules do. A tmp.X folder without git stays with the rules it has.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The cleaner's rule systmp-ticket-scratch also takes idle folders that our own reviews, tests and simulations left in the two temp places, known by the shape of the name and always with the proof: a folder in use, one put there within a day and one with a secret file stay, and what no remote holds is saved and read back before a folder goes. It opens a folder a test left shut before it proves it, as the two scratchpad rules do. A tmp.X folder without git stays with the rules it has.
Readers: disk_janitor.py reads its own RULES; searched tmp-mktemp-shell, tmp-no-git, systmp-ticket-scratch, unlock and unreadable on origin/main: the proof, the save and the unlock exist, what was missing is that this rule looked at ticket names only and kept every folder with a shut folder in it
Writers: disk_janitor.py is the only one that deletes here; worktree-reaper.py removes worktrees and installs the cleaner's copy, and a folder with a worktree of an outside repo stays its business
Callers: com.kipi.disk-janitor (every 2 hours) and com.kipi.disk-janitor-floor (every 5 minutes)
Copies: ~/.config/kipi/disk_janitor.py, installed by the reaper's job
Deliberate break: the rule does not open shut folders, as on main; the old review folder has to stay and its test go red
Live check: the cleaner's own --apply run removes the idle review folders of PR 977 from the system temp folder, and the log names what it saved

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
