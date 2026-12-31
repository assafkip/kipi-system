---
id: ASK-3829-other-requires-again-2
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/main-requires.json
  - q-system/.q-system/scripts/setup_parts.py
  - q-system/.q-system/scripts/new-setup-check.py
  - q-system/.q-system/tests/test_setup_parts_ask_7405.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_setup_parts_ask_7405.py
  - python3 -m pytest -q q-system/.q-system/tests/test_new_setup_check.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/main-requires.json
run_step: "after the merge, new-setup-check.py from the live copy prints a PROTECTION block that names every project's state"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "The list is not on main. GitHub's plan job, run 52882952518 on PR 1966, went red: the separation sweep refused a row in main-requires.json that names a project this public repository may not name. The row moves to the local list."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T02:08:53Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

One list, main-requires.json, says for each project what its main branch requires on GitHub: a default for every project, named rows for the ones that differ, and only names this public repository may hold; the rest is in the local list. The daily setup read compares the real protection with it, names every project's state and each difference, changes no setting, and files one ticket per change of the set, with a count and no names. Builder: Kimi through fleet-run.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One list, main-requires.json, says for each project what its main branch requires on GitHub: a default for every project, named rows for the ones that differ, and only names this public repository may hold; the rest is in the local list. The daily setup read compares the real protection with it, names every project's state and each difference, changes no setting, and files one ticket per change of the set, with a count and no names. Builder: Kimi through fleet-run.sh.
Readers: searched branch protection, required_status_checks, review required, then enforce_admins, reviewer-approved, setup parts; found setup_parts._required, which asked only whether the review check is required, and new-setup-check.py, the daily read that calls it and owns the once-per-change alert; missing: a list of what each project requires, and the comparison of pins, admins, forced push and deletion
Writers: new-setup-check.py writes ~/.local/state/kipi/new-setup-check-protection.json through alert_hooks_on_change, its only writer
Callers: com.kipi.new-setup-check at 07:40 through new-setup-check.py main; setup_parts.py on its own
Copies: the pinned job checkout of com.kipi.new-setup-check, moved by its own job; ~/.config/kipi/main-requires.json holds rows for private projects and is never public
Deliberate break: the pin comparison is dropped, or an unread project is counted as repaired: the new cases have to go red
Live check: after the merge, new-setup-check.py from the live copy prints a PROTECTION block that names every project's state

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
