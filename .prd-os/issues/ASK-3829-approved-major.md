---
id: ASK-3829-approved-major
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/prepush-approved-head.py
  - plugins/kipi-dsse/scripts/prd_road.py
  - q-system/.q-system/tests/test_prepush_approved_head.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_approved_head.py
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py -k leaves_its_commit
required_reviews: []
work_order: stated
new_files: []
run_step: "the repair of PR 1948, a shown regression found after its approval, is pushed through the hook"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T16:16:49Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A commit with an approval can be repaired when a real major is found after it. Seen on PR 1948: the finding ledger takes no finding on a file of the same pull request (ASK-6892), and the push check took only an id from that ledger, so a shown regression could not be repaired. 1. The push check also takes `Finding: finding-4` from the pull request's own work order: a blocker or major, recorded for exactly the commit that was approved, on a file the pull request changes, in the shape the tool writes, named by the pushed commit, and good for one push. The answer still has to be ready, and the push still takes the approval away. 2. A runtime receipt that fails at the close marks its commit as verify does, so that commit can be repaired too. Every state was looked at: a red test, a conflict, a reader's refusal, a red order check, answers out of date and a moved main have a way already. Searched on origin/main: FINDING_RE, named_grave_finding, _spillover_in_diff, order_red, kipi-order-red, raise Stop; found: the push check is the one place that decides, issue_findings.py add is the one writer of an order's findings, verify_order the one writer of the mark. Missing: a reader of the order's findings at the push, and the mark at the close.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A commit with an approval can be repaired when a real major is found after it. Seen on PR 1948: the finding ledger takes no finding on a file of the same pull request (ASK-6892), and the push check took only an id from that ledger, so a shown regression could not be repaired. 1. The push check also takes `Finding: finding-4` from the pull request's own work order: a blocker or major, recorded for exactly the commit that was approved, on a file the pull request changes, in the shape the tool writes, named by the pushed commit, and good for one push. The answer still has to be ready, and the push still takes the approval away. 2. A runtime receipt that fails at the close marks its commit as verify does, so that commit can be repaired too. Every state was looked at: a red test, a conflict, a reader's refusal, a red order check, answers out of date and a moved main have a way already. Searched on origin/main: FINDING_RE, named_grave_finding, _spillover_in_diff, order_red, kipi-order-red, raise Stop; found: the push check is the one place that decides, issue_findings.py add is the one writer of an order's findings, verify_order the one writer of the mark. Missing: a reader of the order's findings at the push, and the mark at the close.
Readers: prepush-approved-head.py judge
Writers: issue_findings.py add for the finding, prd_road.py verify_order and close_order for the mark
Callers: lefthook.yml pre-push approved-head
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: The push check does not read the order's findings; the repair of a major is refused in the test.
Live check: the repair of PR 1948, a shown regression found after its approval, is pushed through the hook

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
