---
id: ASK-7424-stop
title: Detect and stop orphaned processes that spin CPU for hours (two `while True: pass` loops ran 3.5 days)
status: closed
priority: p1
parent_prd: linear:ASK-7424
allowed_files:
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/scripts/disk_janitor.py
  - q-system/.q-system/tests/test_disk_janitor_leftover_stop.py
  - q-system/.q-system/tests/test_disk_janitor_leftovers.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
  - python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_leftover_stop.py
  - python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_leftovers.py
  - python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_released.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_disk_janitor_leftover_stop.py
run_step: "python3 -c \"import sys; sys.path.insert(0, 'q-system/.q-system/scripts'); import disk_janitor as m; print([(x['pid'], x['stop'], x['why']) for x in m.leftover_programs(m._home())][:5])\""
---
<!-- generated-by: prd_split.py prd=linear:ASK-7424 finding=linear-dor at=2026-12-26T22:16:09Z -->

# Detect and stop orphaned processes that spin CPU for hours (two `while True: pass` loops ran 3.5 days)

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7424`

## Acceptance

Part 2 of 3: com.kipi.disk-janitor-floor goes, every 5 minutes, through the programs whose parent is launchd and stops each one that _leftover_verdict (part 1) says stop for; one line in ~/.config/kipi/disk-janitor.log says what was stopped and why. 1. SIGTERM, after 10 seconds SIGKILL, only to that pid and never to a group; the start time is read again before each signal, and a pid with another start gets none. 2. A read that fails is unknown: no signal follows from it, and the log says unknown, never stopped; stopped is only logged when the program is gone. 3. With a made-up home or a shifted clock (JANITOR_HOME, HOME, JANITOR_NOW) only pids named in JANITOR_LEFTOVER_PIDS may get a signal, so no test ends a program of this Mac. 4. When a source cannot be read nothing is stopped, and disk-janitor-last-leftovers.log says so; else that file holds what was kept and why, replaced by each check. 5. leftovers_apply false in disk-janitor.json, or that file being broken, turns the stop off. 6. No argument of a command line is logged. 7. A fault in this step is logged and never stops the disk part. The --leftovers print comes in part 3.

## Work order

Outcome: Part 2 of 3: com.kipi.disk-janitor-floor goes, every 5 minutes, through the programs whose parent is launchd and stops each one that _leftover_verdict (part 1) says stop for; one line in ~/.config/kipi/disk-janitor.log says what was stopped and why. 1. SIGTERM, after 10 seconds SIGKILL, only to that pid and never to a group; the start time is read again before each signal, and a pid with another start gets none. 2. A read that fails is unknown: no signal follows from it, and the log says unknown, never stopped; stopped is only logged when the program is gone. 3. With a made-up home or a shifted clock (JANITOR_HOME, HOME, JANITOR_NOW) only pids named in JANITOR_LEFTOVER_PIDS may get a signal, so no test ends a program of this Mac. 4. When a source cannot be read nothing is stopped, and disk-janitor-last-leftovers.log says so; else that file holds what was kept and why, replaced by each check. 5. leftovers_apply false in disk-janitor.json, or that file being broken, turns the stop off. 6. No argument of a command line is logged. 7. A fault in this step is logged and never stops the disk part. The --leftovers print comes in part 3.
Readers: whoever asks what was stopped reads disk-janitor.log, rule leftover-program; what was kept is in disk-janitor-last-leftovers.log
Writers: disk_janitor.py alone, under disk-janitor.lock
Callers: floor_check, run every 5 minutes by com.kipi.disk-janitor-floor
Copies: ~/.config/kipi/disk_janitor.py is the copy the job runs; com.kipi.worktree-reaper refreshes it from origin/main (deployed-copies.json)
Deliberate break: The start time is no longer read again before SIGTERM; the case of a pid with another start has to go red.
Live check: python3 -c "import sys; sys.path.insert(0, 'q-system/.q-system/scripts'); import disk_janitor as m; print([(x['pid'], x['stop'], x['why']) for x in m.leftover_programs(m._home())][:5])"

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Detect and stop orphaned processes that spin CPU for hours (two `while True: pass` loops ran 3.5 days)

## Amendments

### 2026-12-26T22:16:13Z
Reason: Review of d5e6f775: a failed read is unknown; the list comes over from part 1, the print goes to part 3

Before:
- allowed_files: ['q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/scripts/disk_janitor.py', 'q-system/.q-system/tests/test_disk_janitor_leftover_stop.py', 'q-system/.q-system/tests/test_disk_janitor_leftovers.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py', 'python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_leftover_stop.py', 'python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_leftovers.py', 'python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_released.py']
- disallowed_files: []
- run_step: python3 -c "import sys; sys.path.insert(0, 'q-system/.q-system/scripts'); import disk_janitor as m; print([(x['pid'], x['stop'], x['why']) for x in m.leftover_programs(m._home())][:5])"

After:
- allowed_files: ['q-system/.q-system/hold-label-consumers.json', 'q-system/.q-system/scripts/disk_janitor.py', 'q-system/.q-system/tests/test_disk_janitor_leftover_stop.py', 'q-system/.q-system/tests/test_disk_janitor_leftovers.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py', 'python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_leftover_stop.py', 'python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_leftovers.py', 'python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_released.py']
- disallowed_files: []
- run_step: python3 -c "import sys; sys.path.insert(0, 'q-system/.q-system/scripts'); import disk_janitor as m; print([(x['pid'], x['stop'], x['why']) for x in m.leftover_programs(m._home())][:5])"
