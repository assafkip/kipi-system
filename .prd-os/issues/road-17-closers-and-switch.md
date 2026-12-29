---
id: road-17-closers-and-switch
title: The other closers use the gate, then the gate is switched on
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/linear-alert-triage.py
  - q-system/.q-system/scripts/fleet-health-daily.py
  - q-system/.q-system/scripts/alert-to-linear.py
  - q-system/.q-system/scripts/spillover-linear-check.py
  - q-system/.q-system/scripts/linear-route-decide.py
  - q-system/.q-system/scripts/linear-triage.py
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - q-system/.q-system/tests/test_close_paths.py
  - q-system/.q-system/tests/test_alert_recovery_ask_2551.py
  - q-system/.q-system/tests/test_spillover_linear_check.py
  - q-system/.q-system/tests/test_linear_route_decide.py
  - q-system/.q-system/scripts/test/test_linear_alert_triage.py
  - q-system/.q-system/scripts/test/test-linear-triage.sh
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py
  - python3 -m pytest -q q-system/.q-system/tests/test_alert_recovery_ask_2551.py
  - python3 -m pytest -q q-system/.q-system/tests/test_spillover_linear_check.py
  - python3 -m pytest -q q-system/.q-system/tests/test_linear_route_decide.py
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_linear_alert_triage.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-17-closers-and-switch.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py"
gate_lifecycle: regression
depends_on: [road-07-waits-on-evidence, road-15-close-gate-reports, road-16-chief-closers, road-26-three-numbers]
deliverables_count: 8
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-27 at=2026-12-23T11:58:48Z -->

> **REPLACED on 2026-12-28 by steps D2 and D3 of the plan of 2026-12-27. Do not build this issue.**
> D2 is the Linear setting and the way back from a false Done. D3 is the other closers.
> The status above still says open, because the merge check knows no word for replaced. The text below is history.
> See "Sixth amendment" in `.prd-os/prds/prd-one-road-2026-12-23.md`.

# The other closers use the gate, then the gate is switched on

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 0 tickets that closed after the switch stay Done for more than 15 minutes without a closing receipt, over 24 hours.

RUN step (the deployed path, output kept): After the switch, close one test ticket through each old closer. Read Linear back: each was moved at most once, and none stayed Done without a receipt.

### A merge is not the end of a ticket

Linear marks a ticket Done when a pull request that names it merges, also when work is left. ASK-7790 went to Done twice in one night: at 1:20 AM Pacific on 2026-12-23, when 1503 merged, and at 2:55 AM, when 1513 merged. Both times it was put back by hand, after 27 and 19 minutes. With the closing rule of this plan every ticket has work left after its merge, so every one is hit.

- After the switch the setting is off, and a merge moves the ticket to In Review at most.
- Until then the lane that merged reads the ticket back in the same step. When the RUN output is not on it, the lane puts it back to In Progress and says why in one comment. The job `linear-not-done-reopen.py` runs each hour and does this for one kind of merge only, a plan or a document. It is not a net for the rest.
- Replay: both merges of ASK-7790. Neither moves the ticket to Done.

Linear ticket: ASK-3829. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A recovered alert closes only on an ok from the alert's own check. Silence does not count
- [ ] The route job and the hand triage command can suggest and cannot close
- [ ] The three numbers are counted with road_numbers.py on the day of the switch, 7 days later and 14 days later, and each output is kept on ASK-3829
- [ ] The switch needs 20 sealed records and both closer issues done. Its date is written, and older tickets are left alone
- [ ] The lane that switches the gate on also turns off the Linear team setting that marks a ticket Done at merge, in the same step
- [ ] The closing station makes the live proof, so no ticket waits for a maker that does not exist
- [ ] More than 2 of 20 stops caused by the road itself puts the gate back to reporting
- [ ] A merge never sets a ticket Done while its RUN output is missing. The two merges of ASK-7790 are the replay
