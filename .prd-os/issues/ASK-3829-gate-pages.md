---
id: ASK-3829-gate-pages
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/spec-merge-gate.py
  - q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - q-system/.q-system/scripts/test/test-rearm-degraded-approvals.sh
  - q-system/.q-system/scripts/test/test-converge.sh
  - q-system/.q-system/tests/test_merge_bypass_gate_github_green.py
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, the live copy's check() answers for the approved sync pull requests of 1302 and 2519 files in under 3 seconds and they merge"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "nothing"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T17:22:53Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

merge-bypass-gate.py answers for a pull request of 2519 files inside its 3.2 seconds, because spec-merge-gate.py asks for all pages of the file list at once.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: merge-bypass-gate.py answers for a pull request of 2519 files inside its 3.2 seconds, because spec-merge-gate.py asks for all pages of the file list at once.
Readers: searched pulls/N/files, paginate, _GH_BUDGET_S, time for this check; found spec-merge-gate.py check() as the one reader under the hook's clock; converge.sh and exec_ticket_gate.py page the same list with no such clock; missing: reading the pages side by side
Writers: none; the gate only reads
Callers: merge-bypass-gate.py, pr-verdict-lib.sh automerge_arm, pr-owner.py
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: with the pages read one after the other the side-by-side check goes red
Live check: after the merge, the live copy's check() answers for the approved sync pull requests of 1302 and 2519 files in under 3 seconds and they merge

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T17:50:02Z
Reason: review round 1: the converge fake answers the paged request too, so its test file joins the scope

Before:
- allowed_files: ['q-system/.q-system/scripts/spec-merge-gate.py', 'q-system/.q-system/scripts/test/test-spec-merge-gate.py', 'q-system/.q-system/scripts/test/test-rearm-degraded-approvals.sh', 'q-system/.q-system/tests/test_merge_bypass_gate_github_green.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py']
- disallowed_files: []
- run_step: after the merge, the live copy's check() answers for the approved sync pull requests of 1302 and 2519 files in under 3 seconds and they merge

After:
- allowed_files: ['q-system/.q-system/scripts/spec-merge-gate.py', 'q-system/.q-system/scripts/test/test-spec-merge-gate.py', 'q-system/.q-system/scripts/test/test-rearm-degraded-approvals.sh', 'q-system/.q-system/scripts/test/test-converge.sh', 'q-system/.q-system/tests/test_merge_bypass_gate_github_green.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py']
- disallowed_files: []
- run_step: after the merge, the live copy's check() answers for the approved sync pull requests of 1302 and 2519 files in under 3 seconds and they merge
