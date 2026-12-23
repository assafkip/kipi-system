---
id: road-11-work-order
title: Opus writes a work order for every ticket, and code checks it before a build is paid for
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/linear-dor-drafter.py
  - plugins/kipi-dsse/scripts/work_order.py
  - plugins/kipi-dsse/scripts/test_work_order.py
  - q-system/.q-system/scripts/com.kipi.linear-dor.plist
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/attempts-ledger.py
  - q-system/.q-system/scripts/test/test-attempts-ledger.py
  - q-system/.q-system/scripts/test/test-dor-files-line.py
  - q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_work_order.py
  - python3 q-system/.q-system/scripts/test/test-attempts-ledger.py
  - python3 q-system/.q-system/scripts/test/test-dor-files-line.py
  - python3 q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py
required_reviews: []
bypass_check: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_work_order.py"
gate_lifecycle: regression
depends_on: [road-01-red-base, road-02-filing-decision, road-03-prdos-takes-tickets, road-04-built-search, road-09-hold-writer, road-29-ask-ledger]
deliverables_count: 10
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-13 at=2026-12-23T07:07:34Z -->

# Opus writes a work order for every ticket, and code checks it before a build is paid for

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 20 of 20 new tickets have a stamped order within 30 minutes, each with a test that is red on clean main or an already_done receipt with its proof. Second number: every spec of this plan that has not started when this lands has a stamped order.

RUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.linear-dor`, then read one real ticket back from Linear and run `work_order.py check` on it. Keep the output and the seconds it took.

### The issues of this plan need an order too

The Codex review read these specs as if a model without tools had to build from them. Most say what must be true and leave out the interface. That is right for a plan and wrong for a build. So a spec is the input of an order, not the order:

- `work_order.py check --spec <file>` reads an issue spec the way it reads a ticket. It refuses one that lacks any of: each function or command to add or change with its arguments, exit codes and refusal text; what happens on empty, unreadable and repeated input; the callers; and one named test case for each deliverable.
- When this issue lands, the writer runs it on every spec of this PRD that has not started, and writes what is missing in the order. An open weight seat is never offered an issue of this plan without a stamped order.
- Before this issue lands, the lane that takes a spec is a seat with tools. It reads the code and writes the missing parts into its own spec as its first commit. `road-03` to `road-06` are doing that now.

Linear ticket: ASK-7867. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The class is set when the order is written, not guessed later from title words
- [ ] The order holds: outcome, files, every reader, writer, caller and copy, the test, the class, the live check. Code collects the callers, so a missed one is refused
- [ ] The live check names the place a person or a job sees the result, and code reads that place back. A field that is stored and never shown fails it
- [ ] The test must be red on clean main. A test that passes is rewritten, never closed
- [ ] Already done needs proof: undoing the named lines turns the test red, or the alert's own check answers ok
- [ ] A ticket about a rule must show one bad case refused
- [ ] The files' fingerprints are saved, so a stale order is seen
- [ ] A refusal, a pick or a new ticket starts the writer. The 2 hour run is the backstop
- [ ] The writer falls back to the plan on a credit error
- [ ] Every issue of this plan that has not started gets a stamped order, and an open weight seat is not offered one without it
