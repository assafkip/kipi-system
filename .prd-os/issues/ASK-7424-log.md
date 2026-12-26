---
id: ASK-7424-log
title: Detect and stop orphaned processes that spin CPU for hours (two `while True: pass` loops ran 3.5 days)
status: open
priority: p1
parent_prd: linear:ASK-7424
allowed_files:
  - q-system/.q-system/scripts/disk_janitor.py
  - q-system/.q-system/tests/test_disk_janitor_leftover_stop.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_leftover_stop.py
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -c \"import sys; sys.path.insert(0, 'q-system/.q-system/scripts'); import disk_janitor as m; print([(x['pid'], x['stop'], x['why']) for x in m.leftover_programs(m._home())][:5])\""
---
<!-- generated-by: prd_split.py prd=linear:ASK-7424 finding=linear-dor at=2026-12-26T23:17:09Z -->

# Detect and stop orphaned processes that spin CPU for hours (two `while True: pass` loops ran 3.5 days)

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7424`

## Acceptance

Follow-up of PR 1779: the floor check says what it costs, and the leftover step writes only what changed. 1. floor_check's docstring no longer promises no census and no log line when there is room: it names the leftover step, one ps and one launchctl call per check and one ps and one lsof call per program without a parent. 2. A program whose stop ends in unknown or error gets a line in disk-janitor.log when that state is new or has changed, not on every 5-minute check. 3. disk-janitor-last-leftovers.log is written again only when a program came, went or changed its reason; age and memory alone are no change. 4. Every stop still gets its own line.

## Work order

Outcome: Follow-up of PR 1779: the floor check says what it costs, and the leftover step writes only what changed. 1. floor_check's docstring no longer promises no census and no log line when there is room: it names the leftover step, one ps and one launchctl call per check and one ps and one lsof call per program without a parent. 2. A program whose stop ends in unknown or error gets a line in disk-janitor.log when that state is new or has changed, not on every 5-minute check. 3. disk-janitor-last-leftovers.log is written again only when a program came, went or changed its reason; age and memory alone are no change. 4. Every stop still gets its own line.
Readers: whoever asks what was stopped reads disk-janitor.log, rule leftover-program; what was kept is in disk-janitor-last-leftovers.log
Writers: disk_janitor.py alone, under disk-janitor.lock
Callers: floor_check, run every 5 minutes by com.kipi.disk-janitor-floor
Copies: ~/.config/kipi/disk_janitor.py is the copy the job runs; com.kipi.worktree-reaper refreshes it from origin/main (deployed-copies.json)
Deliberate break: The state of the last check is no longer read; the case of the same unknown program on a second check has to go red.
Live check: python3 -c "import sys; sys.path.insert(0, 'q-system/.q-system/scripts'); import disk_janitor as m; print([(x['pid'], x['stop'], x['why']) for x in m.leftover_programs(m._home())][:5])"

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Detect and stop orphaned processes that spin CPU for hours (two `while True: pass` loops ran 3.5 days)
