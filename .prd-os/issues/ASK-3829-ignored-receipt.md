---
id: ASK-3829-ignored-receipt
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py -k 'jsonl or seal_closes or commit_failed'
required_reviews: []
work_order: stated
new_files: []
run_step: "after the merge, the live copy seals the approved pull request of a project, and its receipt is in the commit"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "three projects also refuse .jsonl in lefthook.yml; each gets its own small pull request under ASK-3829"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T19:31:36Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

In a project whose .gitignore names every .jsonl file, seal commits the order's own close receipt, and nothing else that git ignores.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: In a project whose .gitignore names every .jsonl file, seal commits the order's own close receipt, and nothing else that git ignores.
Readers: searched waits for a commit here, _records, receipts.d, gitignore; found ledger_fragments.py that keeps a tracked legacy ledger for this case, blocked-paths-check.sh that admits receipts by name, and spec-merge-gate.py that wants the receipt file in the pull request; missing: seal does not see a receipt that git ignores
Writers: ledger_fragments.append_line stays the one writer of a receipt; seal stays the one that commits it
Callers: the worker, pr-owner.py and a run by hand with --repo-root on a project
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; the projects get it with the daily sync
Deliberate break: without --ignored in the status call, or without --force in the add, the new test goes red
Live check: after the merge, the live copy seals the approved pull request of a project, and its receipt is in the commit

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T19:53:34Z
Reason: The run step named a project; this repo is public, so the commit hook asked for a general name. Only that word changed.

Before:
- allowed_files: ['plugins/kipi-dsse/scripts/prd_road.py', 'plugins/kipi-dsse/scripts/test_prd_road.py']
- required_checks: ["python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py -k 'jsonl or seal_closes or commit_failed'"]
- disallowed_files: []
- run_step: after the merge, the live copy seals [name of the project taken out, this repo is public] pull request 195 and its receipt is in the commit

After:
- allowed_files: ['plugins/kipi-dsse/scripts/prd_road.py', 'plugins/kipi-dsse/scripts/test_prd_road.py']
- required_checks: ["python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py -k 'jsonl or seal_closes or commit_failed'"]
- disallowed_files: []
- run_step: after the merge, the live copy seals the approved pull request of a project, and its receipt is in the commit
