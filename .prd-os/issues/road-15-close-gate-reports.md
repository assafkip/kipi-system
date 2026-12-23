---
id: road-15-close-gate-reports
title: The close gate checks every close and only reports
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - q-system/.q-system/scripts/linear-sync.py
  - q-system/.q-system/scripts/linear-worker.sh
  - kipi-dispatch.sh
  - q-system/.q-system/scripts/cap-ladder.py
  - settings-template.json
  - q-system/.q-system/scripts/launchd-deploy-gap.py
  - q-system/.q-system/scripts/test_launchd_deploy_gap.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_launchd_deploy_gap.py.json
  - q-system/.q-system/tests/test_linear_sync_close.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - q-system/.q-system/tests/test_close_paths.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_close_paths.py.json
  - q-system/.q-system/scripts/exec_ticket_gate.py
  - q-system/.q-system/tests/test_exec_ticket_gate.py
  - .claude/settings.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py
  - python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py
  - python3 -m pytest -q q-system/.q-system/tests/test_linear_sync_close.py
  - python3 -m pytest -q q-system/.q-system/scripts/test_launchd_deploy_gap.py
  - python3 -m pytest -q q-system/.q-system/tests/test_exec_ticket_gate.py
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py"
gate_lifecycle: regression
depends_on: [road-02-filing-decision, road-14-one-light, road-27-session-lanes, road-29-ask-ledger]
deliverables_count: 5
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-17 at=2026-12-23T07:07:34Z -->

# The close gate checks every close and only reports

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: Its answer is right on 20 of 20 replayed closes, and it has seen 20 real sealed records.

RUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.dispatch` after a merge, then read the gate's own log: one answer for that ticket, naming the receipt and the live check it read.

### The connector guard

It is on main already: `done_guard()` and `hook()` in `exec_ticket_gate.py`, called by one matcher, `mcp__linear__save_issue`, in both settings files. The connector now also offers `UpdateIssue` and `BulkUpdateIssue`, and a second Linear connector has another prefix. A Done set through those meets no guard today. Do not write a second guard.

- The matcher becomes `mcp__[A-Za-z0-9_-]+__(save_issue|UpdateIssue|BulkUpdateIssue)`. The script then asks whether the call sets a state. A call that sets none passes at once.
- The two new tools name a state by its id. The guard resolves the id to its type, once, and keeps it in a cache. An id it cannot resolve is refused, with the reason.
- A bulk call is refused as a whole when one ticket in it is refused, and the refusal names that ticket.
- Cases in `test_exec_ticket_gate.py`: each tool with Done, with Canceled, with a label only; a bulk call with one bad ticket; another prefix; an id that cannot be resolved.

Linear ticket: ASK-3829. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] close needs the sealed record, the merge, and the live check on the copy the jobs run from
- [ ] launchd-deploy-gap.py (closed pull request 361) answers whether a commit is live for a job. Its stale reference fault is fixed first
- [ ] The connector guard is `done_guard` in exec_ticket_gate.py. It watches save_issue, UpdateIssue and BulkUpdateIssue on every Linear connector, whatever its prefix. The new matcher goes in through the apply script, never by hand
- [ ] An already_done receipt, or a cancel with a reason code can check, also closes
- [ ] Moves made by the sweep are counted apart from real returns
