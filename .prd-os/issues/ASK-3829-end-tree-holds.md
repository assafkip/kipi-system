---
id: ASK-3829-end-tree-holds
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/worktree-reaper.json
  - q-system/.q-system/tests/test_worktree_reaper_ends.py
disallowed_files: []
required_checks:
  - python3 -c "import json, sys; held = json.load(open('q-system/.q-system/worktree-reaper.json'))['held_until']; print('FAIL' if held else 'PASS', 'no worktree is held by name', sorted(held)); sys.exit(bool(held))"
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worktree_reaper_ends.py
required_reviews: []
work_order: stated
run_step: "the reaper's own --apply run removes the trees its dry run named, and each save opens: the commit is in the salvage ref and the files are in the archive"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T21:20:02Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

worktree-reaper.json no longer holds five worktrees by name, so worktree-reaper.py judges them by its normal rules: it saves what GitHub does not have and removes them. No limit, no other key and no code changes. A tree it keeps for another reason, such as the open PR of ask-3866-open, stays.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: worktree-reaper.json no longer holds five worktrees by name, so worktree-reaper.py judges them by its normal rules: it saves what GitHub does not have and removes them. No limit, no other key and no code changes. A tree it keeps for another reason, such as the open PR of ask-3866-open, stays.
Readers: worktree-reaper.py run() reads held_until; searched held_until and lock_stale_days on origin/main: it reads both and saves before it removes, nothing is missing in code, only these five lines keep the trees
Writers: none, the file is edited by hand in a PR
Callers: com.kipi.worktree-reaper (every 30 minutes, a full pass at most every 2 hours)
Copies: ~/.local/state/kipi/jobs/com.kipi.worktree-reaper/kipi-system, moved by its own job
Deliberate break: the five lines are back, as on main: the first check has to go red
Live check: the reaper's own --apply run removes the trees its dry run named, and each save opens: the commit is in the salvage ref and the files are in the archive

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T21:23:45Z
Reason: the first check names its case as PASS or FAIL, so a red run can be read by name; what it checks is the same

Before:
- allowed_files: ['q-system/.q-system/worktree-reaper.json']
- required_checks: ['python3 -c "import json; c = json.load(open(\'q-system/.q-system/worktree-reaper.json\')); assert c[\'held_until\'] == {}, c[\'held_until\']"', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worktree_reaper_ends.py']
- disallowed_files: []
- run_step: the reaper's own --apply run removes the trees its dry run named, and each save opens: the commit is in the salvage ref and the files are in the archive

After:
- allowed_files: ['q-system/.q-system/worktree-reaper.json']
- required_checks: ['python3 -c "import json, sys; held = json.load(open(\'q-system/.q-system/worktree-reaper.json\'))[\'held_until\']; print(\'FAIL\' if held else \'PASS\', \'no worktree is held by name\', sorted(held)); sys.exit(bool(held))"', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worktree_reaper_ends.py']
- disallowed_files: []
- run_step: the reaper's own --apply run removes the trees its dry run named, and each save opens: the commit is in the salvage ref and the files are in the archive

### 2026-12-29T21:25:45Z
Reason: verify counts a break only through a named test file, and none reads the five lines; the lead allowed one case

Before:
- allowed_files: ['q-system/.q-system/worktree-reaper.json']
- required_checks: ['python3 -c "import json, sys; held = json.load(open(\'q-system/.q-system/worktree-reaper.json\'))[\'held_until\']; print(\'FAIL\' if held else \'PASS\', \'no worktree is held by name\', sorted(held)); sys.exit(bool(held))"', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worktree_reaper_ends.py']
- disallowed_files: []
- run_step: the reaper's own --apply run removes the trees its dry run named, and each save opens: the commit is in the salvage ref and the files are in the archive

After:
- allowed_files: ['q-system/.q-system/worktree-reaper.json', 'q-system/.q-system/tests/test_worktree_reaper_ends.py']
- required_checks: ['python3 -c "import json, sys; held = json.load(open(\'q-system/.q-system/worktree-reaper.json\'))[\'held_until\']; print(\'FAIL\' if held else \'PASS\', \'no worktree is held by name\', sorted(held)); sys.exit(bool(held))"', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worktree_reaper_ends.py']
- disallowed_files: []
- run_step: the reaper's own --apply run removes the trees its dry run named, and each save opens: the commit is in the salvage ref and the files are in the archive
