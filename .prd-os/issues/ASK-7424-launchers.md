---
id: ASK-7424-launchers
title: Detect and stop orphaned processes that spin CPU for hours (two `while True: pass` loops ran 3.5 days)
status: closed
priority: p1
parent_prd: linear:ASK-7424
allowed_files:
  - q-system/.q-system/scripts/disk_janitor.py
  - q-system/.q-system/tests/test_disk_janitor_leftovers.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_leftovers.py
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -c \"import sys; sys.path.insert(0, 'q-system/.q-system/scripts'); import disk_janitor as m; f = m._leftover_facts(m._home()); print(len(f['rows']), [m._leftover_verdict(r, f, m._home())[2] for r in f['rows'] if r['ppid'] == 1 and r['uid'] == m.os.getuid()][:5])\""
---
<!-- generated-by: prd_split.py prd=linear:ASK-7424 finding=linear-dor at=2026-12-26T22:50:51Z -->

# Detect and stop orphaned processes that spin CPU for hours (two `while True: pass` loops ran 3.5 days)

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7424`

## Acceptance

Part 3 of 3: what the box of Kimi and Ergo leaves behind is judged too. 1. A run's folder named in the environment, the command or the open files (opencode/build-<pid>.<x>, review-scratch/run.<x> or ctx.<x>) is a mark of ours: over when that pid, or the one in .review-pid, is dead or the folder is gone; a run that lives or cannot be told keeps the program. 2. A launchd job is no mark: macOS gives its name only to the job's own program, what that starts carries XPC_SERVICE_NAME=0 and is kept. No print: part 2 writes what is kept, and why, to disk-janitor-last-leftovers.log.

## Work order

Outcome: Part 3 of 3: what the box of Kimi and Ergo leaves behind is judged too. 1. A run's folder named in the environment, the command or the open files (opencode/build-<pid>.<x>, review-scratch/run.<x> or ctx.<x>) is a mark of ours: over when that pid, or the one in .review-pid, is dead or the folder is gone; a run that lives or cannot be told keeps the program. 2. A launchd job is no mark: macOS gives its name only to the job's own program, what that starts carries XPC_SERVICE_NAME=0 and is kept. No print: part 2 writes what is kept, and why, to disk-janitor-last-leftovers.log.
Readers: clear_leftovers (part 2, PR 1779) reads the verdicts
Writers: disk_janitor.py alone, under disk-janitor.lock
Callers: _leftover_verdict; part 2 calls it from floor_check, every 5 minutes by com.kipi.disk-janitor-floor
Copies: ~/.config/kipi/disk_janitor.py is the copy the job runs; com.kipi.worktree-reaper refreshes it from origin/main (deployed-copies.json)
Deliberate break: A run that still lives no longer keeps the program; the case of a living build has to go red.
Live check: python3 -c "import sys; sys.path.insert(0, 'q-system/.q-system/scripts'); import disk_janitor as m; f = m._leftover_facts(m._home()); print(len(f['rows']), [m._leftover_verdict(r, f, m._home())[2] for r in f['rows'] if r['ppid'] == 1 and r['uid'] == m.os.getuid()][:5])"

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Detect and stop orphaned processes that spin CPU for hours (two `while True: pass` loops ran 3.5 days)

## Amendments

### 2026-12-26T22:52:01Z
Reason: Cut onto main: the box alone, no print

Before:
- allowed_files: ['q-system/.q-system/scripts/disk_janitor.py', 'q-system/.q-system/tests/test_disk_janitor_leftovers.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_leftovers.py', 'python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py']
- disallowed_files: []
- run_step: python3 -c "import sys; sys.path.insert(0, 'q-system/.q-system/scripts'); import disk_janitor as m; f = m._leftover_facts(m._home()); print(len(f['rows']), [m._leftover_verdict(r, f, m._home())[2] for r in f['rows'] if r['ppid'] == 1 and r['uid'] == m.os.getuid()][:5])"

After:
- allowed_files: ['q-system/.q-system/scripts/disk_janitor.py', 'q-system/.q-system/tests/test_disk_janitor_leftovers.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_leftovers.py', 'python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py']
- disallowed_files: []
- run_step: python3 -c "import sys; sys.path.insert(0, 'q-system/.q-system/scripts'); import disk_janitor as m; f = m._leftover_facts(m._home()); print(len(f['rows']), [m._leftover_verdict(r, f, m._home())[2] for r in f['rows'] if r['ppid'] == 1 and r['uid'] == m.os.getuid()][:5])"
