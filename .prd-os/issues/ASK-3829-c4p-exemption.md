---
id: ASK-3829-c4p-exemption
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/problem_classes.py
  - q-system/.q-system/tests/test_problem_classes.py
  - q-system/.q-system/problem-classes.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_problem_classes.py
required_reviews: []
work_order: stated
run_step: "problem_classes.py stop with the message of 2c7a5916f exits 0 with the order c4m-nightly-seen and 1 with the order c4p-exemption, against the live state"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T14:18:50Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An entry in match.not_tickets can name one order, and then exempts only the work of that order. The entry that switched class C11 off for all of ASK-3829 names the order it was written for.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An entry in match.not_tickets can name one order, and then exempts only the work of that order. The entry that switched class C11 off for all of ASK-3829 names the order it was written for.
Readers: place() in problem_classes.py, through stop_answer (the commit-msg hook and the stop command) and place_prs (refresh)
Writers: a pull request edits problem-classes.json; no script writes it
Callers: lefthook.yml commit-msg, queue-throughput-watch.py runs refresh
Copies: the jobs' checkout under dispatch/kipi-system, moved by its own job
Deliberate break: the entry of an order is matched by its ticket again; the message under another order has to be refused and is not
Live check: problem_classes.py stop with the message of 2c7a5916f exits 0 with the order c4m-nightly-seen and 1 with the order c4p-exemption, against the live state

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
