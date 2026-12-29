---
id: ASK-3829-disk-ticket-scratch
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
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
new_files: []
run_step: "the cleaner's own --apply run removes the ten idle folders of one ticket from the per-user temp folder, and the log names what it saved"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T18:03:52Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The cleaner's rule for idle ticket-named folders, systmp-ticket-scratch, also looks in the per-user temp folder, with the same age, gate and proof as in /private/tmp. A folder in use, one put there recently and one with a secret file stay; what no remote holds is saved and read back before a folder goes.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The cleaner's rule for idle ticket-named folders, systmp-ticket-scratch, also looks in the per-user temp folder, with the same age, gate and proof as in /private/tmp. A folder in use, one put there recently and one with a secret file stay; what no remote holds is saved and read back before a folder goes.
Readers: disk_janitor.py itself reads the RULES list; searched systmp-ticket-scratch and tmp-mkdtemp on origin/main, found this one rule for ticket names, and it lacked the per-user temp folder
Writers: disk_janitor.py is the only one that deletes; disk_dips.py records and deletes nothing
Callers: com.kipi.disk-janitor (daily) and com.kipi.disk-janitor-floor (every 5 minutes)
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the rule looks in /private/tmp only, as on main; the three user_temp cases have to go red
Live check: the cleaner's own --apply run removes the ten idle folders of one ticket from the per-user temp folder, and the log names what it saved

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T18:12:23Z
Reason: the problem-class gate (C15) asks for an RCA before this change; its file joins the scope

Before:
- allowed_files: ['q-system/.q-system/scripts/disk_janitor.py', 'q-system/.q-system/tests/test_disk_janitor_session_scratch.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_disk_janitor_session_scratch.py']
- disallowed_files: []
- run_step: the cleaner's own --apply run removes the ten idle folders of one ticket from the per-user temp folder, and the log names what it saved

After:
- allowed_files: ['q-system/.q-system/scripts/disk_janitor.py', 'q-system/.q-system/tests/test_disk_janitor_session_scratch.py', 'q-system/output/rca/rca-ticket-scratch-second-temp-root-2026-12-29.md']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_disk_janitor_session_scratch.py']
- disallowed_files: []
- run_step: the cleaner's own --apply run removes the ten idle folders of one ticket from the per-user temp folder, and the log names what it saved
